"""Read-only connection checks shared by Test, Create and Update."""

import asyncio

from fastapi import HTTPException
from redis import exceptions as errors
from redis.cluster import REDIS_CLUSTER_HASH_SLOTS


async def cluster_info(client, cluster, enterprise):
    """Probe the seed without following its topology in single-endpoint mode."""
    try:
        info = await client.cluster("INFO")
    except errors.ResponseError as exc:
        if cluster:
            if isinstance(exc, errors.NoPermissionError):
                raise
            if enterprise:
                raise HTTPException(422, "OSS Cluster API를 확인할 수 없습니다. 이 DB에서 API를 활성화했는지 확인하거나 Single endpoint를 선택하세요.") from None
            raise HTTPException(422, "CLUSTER INFO에 실패했습니다. Redis Cluster 주소를 확인하거나 Single endpoint를 선택하세요.") from None
        # A PING-only ACL does not prove a server is standalone. For Enterprise,
        # internal sharding is distinct from support for client-side routing.
        if "cluster support disabled" in str(exc).lower():
            return None
        if not enterprise:
            try:
                status = await client.info("cluster")
            except errors.ResponseError:
                status = {}
            if status.get("cluster_enabled") in (0, "0"):
                return None
            if status.get("cluster_enabled") in (1, "1"):
                raise HTTPException(422, "Redis Cluster가 감지됐습니다. 연결 방식에서 Cluster를 선택하세요.") from None
        return {}
    if not isinstance(info, dict) or not info.get("cluster_state"):
        raise HTTPException(422, "CLUSTER INFO 응답을 확인할 수 없습니다.")
    if not cluster:
        if enterprise:
            raise HTTPException(422, "OSS Cluster API가 감지됐습니다. OSS Cluster compatible을 선택하세요.")
        raise HTTPException(422, "Redis Cluster가 감지됐습니다. 연결 방식에서 Cluster를 선택하세요.")
    return info


async def check_mode(client, profile, node_clients):
    """PING has succeeded. Verify the selected routing mode without writing keys."""
    cluster = profile.get("cluster", False)
    enterprise = profile.get("product") == "enterprise"
    try:
        async with asyncio.timeout(10 if cluster else 4):
            info = await cluster_info(client, cluster, enterprise)
            if not cluster:
                return {"mode": "proxy", "ping_only": True} if info == {} else {"mode": "proxy"}
            if info["cluster_state"] != "ok":
                raise HTTPException(422, "클러스터 상태가 정상이 아닙니다. CLUSTER INFO의 cluster_state를 확인하세요.")
            if ("cluster_slots_assigned" in info and
                    int(info["cluster_slots_assigned"]) != REDIS_CLUSTER_HASH_SLOTS):
                raise HTTPException(422, "클러스터 슬롯 16,384개가 모두 할당되지 않았습니다.")

            # Use the same discovery, TLS settings and full-coverage requirement
            # as the observer. Enterprise can advertise multiple shards per proxy.
            nodes = await node_clients(profile)
            if not nodes:
                raise HTTPException(422, "클러스터에서 기본 노드를 찾지 못했습니다.")
            limit = asyncio.Semaphore(16)

            async def ping(node):
                async with limit:
                    return await node.ping()

            try:
                replies = await asyncio.gather(*(ping(node) for _, node in nodes), return_exceptions=True)
            finally:
                await asyncio.gather(*(node.aclose() for _, node in nodes), return_exceptions=True)
            reached = sum(reply is True for reply in replies)
            if reached != len(nodes):
                detail = "일부 기본 노드의 PING에 실패했습니다. 노드 주소, 포트, TLS와 ACL을 확인하세요."
                raise HTTPException(422, f"{detail} · {reached}/{len(nodes)}")
            return {"mode": "cluster", "primaries": reached, "slots": REDIS_CLUSTER_HASH_SLOTS}
    except errors.NoPermissionError:
        raise HTTPException(422, "클러스터 검사 권한이 없습니다. ACL에서 CLUSTER INFO, CLUSTER SLOTS, COMMAND 권한을 확인하세요.") from None
    except (TimeoutError, errors.TimeoutError):
        raise HTTPException(422, "클러스터 검사 시간이 초과됐습니다. 노드의 네트워크 연결을 확인하세요.") from None
    except (errors.RedisError, errors.RedisClusterException, OSError, ValueError, TypeError, IndexError, KeyError, OverflowError):
        # Drivers may include addresses and credentials in discovery errors.
        raise HTTPException(422, "클러스터 구성을 읽지 못했습니다. CLUSTER SLOTS와 COMMAND 권한, 슬롯 할당과 노드 접근을 확인하세요.") from None
