"""Data verdicts are independent of process exit status and never rewrite history."""
import re

ACTIVE = {'QUEUED', 'STARTING', 'RUNNING', 'CANCELLING'}
COUNTERS = re.compile(r'(OK|TYPE|VALUE|TTL|MISSING)\s+([\d,]+)')
RUNTIME_ERROR = re.compile(r'unable to connect|connection refused|(?:^|\s)(?:NOAUTH|WRONGPASS|NOPERM)\b|\b(?:[\w.]+Exception|Traceback)\b|(?:read|write|connect)\s+timed out', re.I)


def observe(evidence, line):
    e = dict(evidence)
    if RUNTIME_ERROR.search(line):
        e['runtime_error'] = True
    if line.strip() == 'Verification failed:':
        e['difference_summary'] = True
    if re.match(r'^(?:\d{4}-\d{2}-\d{2} \S+ (?:INFO|WARN|ERROR) )?Comparing\s',line):
        size = re.search(r'\]\s+([\d,]+)/([\d,]+)\s', line)
        if size:
            done, total = [int(v.replace(',', '')) for v in size.groups()]
            e['source_scanned'] = done
            e['source_total'] = total
            e['complete'] = done == total and ('100%' in line or total == 0)
        # Native progress counters are cumulative; repeated final lines must not add.
        e['counts'] = {k: int(v.replace(',', '')) for k, v in COUNTERS.findall(line)}
        tail = line.rsplit('/s', 1)[-1] if '/s' in line else ''
        e['unrecognized_summary'] = bool(COUNTERS.sub('', tail).strip())
    elif e.get('difference_summary') and re.fullmatch(r'(?:\s*(?:OK|TYPE|VALUE|TTL|MISSING)\s+[\d,]+\s*)+', line):
        e['counts'] = {**e.get('counts', {}), **{k: int(v.replace(',', '')) for k, v in COUNTERS.findall(line)}}
    return e


def verdict(run, evidence=None):
    e = evidence or {}
    counts = e.get('counts', {})
    different = sum(counts.get(k, 0) for k in ['TYPE', 'VALUE', 'TTL', 'MISSING'])
    status, code = run.get('status'), run.get('exit_code')
    if status in ACTIVE:
        result = 'PENDING'
    elif status in {'CANCELLED', 'UNKNOWN'}:
        result = 'INCOMPLETE'
    elif e.get('runtime_error'):
        result = 'ERROR'
    elif status == 'FAILED':
        result = 'DIFFERENT' if code == 1 and different and (e.get('complete') or e.get('difference_summary')) else 'ERROR'
    elif status == 'SUCCEEDED' and code == 0:
        if different and e.get('complete'):
            result = 'DIFFERENT'
        elif e.get('complete') and e.get('source_total') == 0:
            result = 'EMPTY'
        elif e.get('complete') and counts.get('OK', 0) == e.get('source_total') and counts.get('OK', 0) > 0 and not e.get('unrecognized_summary'):
            result = 'SAME'
        else:
            result = 'UNDETERMINED'
    else:
        result = 'UNDETERMINED'
    return {'status': result, 'overall_status': result, 'matching': counts.get('OK'), 'different': different if counts else None,
            'counts': counts, 'source_scanned': e.get('source_scanned'),
            'source_total': e.get('source_total'), 'source': 'riotx-summary' if e else 'unavailable',
            'scope': 'source-keys'}


def overall_status(forward):
    reverse = forward.get('target_check')
    if not reverse:
        return forward['status']
    if forward['status'] not in {'SAME','DIFFERENT','EMPTY'}:
        return forward['status']
    if reverse['status'] != 'COMPLETE':
        return 'INCOMPLETE'
    if forward['status'] == 'DIFFERENT' or reverse['count'] or reverse.get('outside_source_type'):
        return 'DIFFERENT'
    if forward['status'] == 'EMPTY' and reverse['scanned'] == 0:
        return 'EMPTY'
    if forward['status'] == 'SAME' and reverse['scanned'] > 0:
        return 'SAME'
    return 'UNDETERMINED'


def from_logs(run, logs):
    e = {}
    for log in logs:
        if log.get('origin') == 'riotx':
            e = observe(e, log.get('message', ''))
    return verdict(run, e)
