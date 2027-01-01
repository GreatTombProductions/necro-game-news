"""Offline regressions for S55 recon evidence and safe approved-add publication.

Run: ./venv/bin/python -m unittest discover -s scripts -p test_recon_contract.py
"""
import io
import json
import subprocess
import unittest
from unittest.mock import patch

import add_game_to_yaml as add
import recon_releases as recon


class EvidenceTests(unittest.TestCase):
    # Regression: S55 found --deep silently cut evidence at 550 characters;
    # date labels also could not prove whether a watchlisted game had released.
    def response(self, **overrides):
        data = {
            "type": "game", "name": "Fixture",
            "release_date": {"date": "October 2026", "coming_soon": True},
            "detailed_description": "<p>" + "A" * 600 + "</p>Raise the dead &amp; command them.",
        }
        data.update(overrides)
        return io.BytesIO(json.dumps({"42": {"success": True, "data": data}}).encode())

    def test_deep_retains_tail_and_release_gate(self):
        with patch.object(recon.urllib.request, "urlopen", return_value=self.response()), \
                patch.object(recon.time, "sleep"):
            result = recon.verify_deep(42, 1)
        self.assertIn("Raise the dead & command them.", result["desc"])
        self.assertGreater(len(result["desc"]), 550)
        self.assertTrue(result["coming_soon"])
        self.assertEqual(result["canonical_id"], 42)

    # Invariant: DLC triage needs the parent id; absent release evidence stays
    # unknown, not false/released. Both modes must preserve these API facts.
    def test_dlc_parent_and_unknown_release(self):
        for fetcher in (recon.verify, recon.verify_deep):
            with self.subTest(fetcher=fetcher.__name__), \
                    patch.object(recon.urllib.request, "urlopen", return_value=self.response(
                        type="dlc", release_date={}, fullgame={"appid": "7", "name": "Base"})), \
                    patch.object(recon.time, "sleep"):
                result = fetcher(42, 1)
            self.assertEqual(result["fullgame"]["appid"], "7")
            self.assertIsNone(result["coming_soon"])


class SweepTests(unittest.TestCase):
    def test_partial_sweep_keeps_results_and_names_only_unrecovered_pages(self):
        import tempfile
        from pathlib import Path
        from urllib.error import HTTPError

        rate_limit = HTTPError('https://example.org', 429, 'slow down', {}, None)
        hit = {'appid': 42, 'name': 'Necromancer', 'released': '2027'}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'result.json'
            with patch('sys.argv', ['recon', '--terms', 'lich', '--json', str(path)]), \
                    patch.object(recon, 'load_tracked', return_value=(set(), set())), \
                    patch.object(recon, 'fetch_search', side_effect=[rate_limit, [hit], rate_limit, rate_limit]), \
                    patch.object(recon.time, 'sleep'):
                self.assertNotEqual(recon.main(), 0)
            result = json.loads(path.read_text())
            self.assertEqual(result['failed_pages'], [{'term': 'lich', 'page': 1}])
            self.assertEqual(result['strong'][0]['appid'], 42)


class BloodTermsTests(unittest.TestCase):
    # S65: --blood sweeps the sanguine registry with its own term set. The
    # necro default must not change shape when the blood set is added.
    def test_blood_relevance_uses_blood_terms(self):
        self.assertEqual(recon.relevance({"name": "Vampire Survivors Clone"}, "blood"), "strong")
        self.assertEqual(recon.relevance({"name": "Hemomancy Academy"}, "blood"), "strong")
        self.assertEqual(recon.relevance({"name": "Blood Barons"}, "blood"), "weak")
        self.assertEqual(recon.relevance({"name": "Unrelated Farming Sim"}, "blood"), "search-only")

    def test_necro_default_unchanged(self):
        self.assertEqual(recon.relevance({"name": "Vampire Survivors Clone"}), "search-only")
        self.assertEqual(recon.relevance({"name": "Necromancer Park"}), "strong")
        self.assertEqual(recon.relevance({"name": "Blood Barons"}), "search-only")

    def test_blood_search_terms_cover_name_matches(self):
        # Every primary term is searched, so a name match can only be missed
        # when the game is already tracked (S58 mechanism), not by term gap.
        for term in recon.BLOOD_PRIMARY_TERMS:
            self.assertIn(term, recon.BLOOD_SEARCH_TERMS)
        self.assertTrue(recon.BLOOD_SECONDARY_TERMS)


class PublishTests(unittest.TestCase):
    # Invariant: shared-index sibling work cannot enter an approved registry
    # update, and a failed commit cannot be followed by a push/success claim.
    def test_publish_uses_isolated_commit_with_stats(self):
        with patch.object(subprocess, "run") as run:
            self.assertTrue(add.deploy())
        commands = [call.args[0] for call in run.call_args_list]
        commit = commands[1]
        self.assertEqual(commit[:2], ["greattomb", "git-commit-isolated"])
        self.assertIn("./frontend/public/data/stats.json", commit)
        self.assertIn("./frontend/public/data/blood_stats.json", commit)
        self.assertEqual(commands[2], ["git", "push", "origin", "main"])
        self.assertTrue(run.call_args_list[1].kwargs["check"])

    def test_cli_propagates_failed_deploy_after_sync(self):
        argv = ['add_game_to_yaml.py', '--steam-id', '42', '--name', 'Fixture',
                '--dim1', 'a', '--dim2', 'character', '--dim3', 'explicit', '--deploy']
        with patch('sys.argv', argv), patch.object(add, 'load_yaml', return_value={'games': []}), \
                patch.object(add, 'save_yaml'), patch.object(add, 'sync_to_database', return_value=True), \
                patch.object(add, 'deploy', return_value=False) as deploy:
            self.assertNotEqual(add.main(), 0)
            deploy.assert_called_once()

    def test_failed_commit_stops_before_push(self):
        with patch.object(subprocess, "run", side_effect=[
            subprocess.CompletedProcess([], 0), subprocess.CalledProcessError(1, "commit")
        ]) as run:
            self.assertFalse(add.deploy())
        self.assertEqual(run.call_count, 2)


if __name__ == "__main__":
    unittest.main()
