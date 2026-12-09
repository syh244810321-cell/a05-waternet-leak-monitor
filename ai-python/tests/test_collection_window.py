from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from waternet_ai.pipeline import AiPipeline


class CollectionWindowTest(TestCase):
    def test_managed_collection_rejects_stale_windows_and_resets_on_new_lease(self):
        pipeline = AiPipeline.__new__(AiPipeline)
        pipeline._config = object()
        pipeline._collection_start = None
        pipeline._analyzer = object()

        def window(end):
            return SimpleNamespace(collect_time=datetime.fromtimestamp(end), agg_window_sec=60)

        with TemporaryDirectory() as folder:
            pipeline._collection_start_file = Path(folder) / "started-at"
            renewal = Path(folder) / "collect-until"
            with patch("waternet_ai.pipeline.time.time", return_value=1200), patch(
                "waternet_ai.pipeline.LeakAnalyzer"
            ) as analyzer:
                self.assertFalse(pipeline._accept_collection_window(window(1199)))
                pipeline._collection_start_file.write_text("1100")
                renewal.write_text("1210")
                self.assertFalse(pipeline._accept_collection_window(window(1159)))
                self.assertTrue(pipeline._accept_collection_window(window(1160)))
                renewal.write_text("1220")
                self.assertTrue(pipeline._accept_collection_window(window(1180)))
                analyzer.assert_called_once_with(pipeline._config)

                renewal.write_text("1200")
                self.assertFalse(pipeline._accept_collection_window(window(1200)))
                pipeline._collection_start_file.write_text("1140")
                renewal.write_text("1220")
                self.assertFalse(pipeline._accept_collection_window(window(1199)))
                self.assertTrue(pipeline._accept_collection_window(window(1200)))
                self.assertEqual(analyzer.call_count, 2)
