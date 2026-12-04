"""Keep managed TLS verification policy across RIOTX option renames."""
import unittest
from unittest.mock import patch

from fastapi import HTTPException
from backend import main as wb


class RuntimeOptionTests(unittest.TestCase):
    def test_tls_verification_cannot_be_disabled_through_new_runtime_options(self):
        for kind, option in [('replicate', 'source-tls-verify'),
                             ('replicate', 'target-tls-verify'),
                             ('file-import', 'tls-verify')]:
            with self.subTest(kind=kind, option=option):
                job = dict(kind=kind, source_id='source', target_id='target',
                           options={option: 'NONE'}, arguments=[])
                profile = dict(url='redis://test-only:6379/0', product='redis')
                # Even an option advertised by the runtime remains managed.
                with patch.dict(wb.capabilities, {kind: dict(available=True, options=['--'+option])}), \
                     patch.object(wb, 'secret_profile', return_value=profile):
                    with self.assertRaises(HTTPException) as error:
                        wb.build_command(job, 'test-run')
                self.assertEqual(error.exception.status_code, 422)
