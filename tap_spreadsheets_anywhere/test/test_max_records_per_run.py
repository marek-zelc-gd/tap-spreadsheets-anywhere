import unittest
from datetime import datetime, timezone
from unittest import mock

import tap_spreadsheets_anywhere


def _ts(minute):
    return datetime(2026, 12, 6, 18, minute, 1, tzinfo=timezone.utc)


class _Stream:
    tap_stream_id = 'observations_v2'
    key_properties = ['id']

    class schema:
        @staticmethod
        def to_dict():
            return {'type': 'object', 'properties': {}}


class _Catalog:
    def get_selected_streams(self, state):
        return [_Stream()]


class TestMaxRecordsPerRun(unittest.TestCase):
    """Files are listed as (key, last_modified, rows); the limit must never cut a file
    and must never stop between two files that share a last_modified."""

    def _sync(self, files, limit):
        rows = {key: n for key, _, n in files}
        written = {}

        def write_file(key, table_spec, schema, max_records=-1):
            n = rows[key] if max_records <= 0 else min(rows[key], max_records)
            written[key] = n
            return n

        states = []
        config = {'tables': [{'name': 'observations_v2', 'path': 's3://bucket', 'pattern': '.*',
                              'start_date': '2026-01-01T00:00:00Z', 'max_records_per_run': limit}]}
        with mock.patch.object(tap_spreadsheets_anywhere.file_utils, 'get_matching_objects',
                               return_value=[{'key': k, 'last_modified': lm} for k, lm, _ in files]), \
                mock.patch.object(tap_spreadsheets_anywhere.file_utils, 'write_file', side_effect=write_file), \
                mock.patch.object(tap_spreadsheets_anywhere, 'override_schema_with_config', return_value={}), \
                mock.patch.object(tap_spreadsheets_anywhere.singer, 'write_schema'), \
                mock.patch.object(tap_spreadsheets_anywhere.singer, 'write_state',
                                  side_effect=lambda s: states.append(dict(s['observations_v2']))):
            tap_spreadsheets_anywhere.sync(config, {}, _Catalog())
        return written, states

    def test_files_with_same_last_modified_are_synced_whole(self):
        # The case from production: two projects export the same hour at the same moment.
        files = [('project_a/18-00.csv', _ts(20), 8348),
                 ('project_b/18-00.csv.gz', _ts(20), 6581),
                 ('project_a/18-20.csv', _ts(40), 500)]
        written, states = self._sync(files, 10000)
        self.assertEqual(written, {'project_a/18-00.csv': 8348, 'project_b/18-00.csv.gz': 6581})
        self.assertEqual(states[-1], {'modified_since': _ts(20).isoformat()})

    def test_limit_stops_after_whole_file(self):
        files = [('a', _ts(0), 6000), ('b', _ts(20), 6000), ('c', _ts(40), 6000)]
        written, states = self._sync(files, 10000)
        self.assertEqual(written, {'a': 6000, 'b': 6000})
        self.assertEqual(states[-1], {'modified_since': _ts(20).isoformat()})

    def test_file_larger_than_limit_is_synced_whole(self):
        written, _ = self._sync([('a', _ts(0), 15000), ('b', _ts(20), 10)], 10000)
        self.assertEqual(written, {'a': 15000})

    def test_no_limit_syncs_everything(self):
        files = [('a', _ts(0), 6000), ('b', _ts(20), 6000)]
        written, states = self._sync(files, -1)
        self.assertEqual(written, {'a': 6000, 'b': 6000})
        self.assertEqual(len(states), 2)


if __name__ == '__main__':
    unittest.main()
