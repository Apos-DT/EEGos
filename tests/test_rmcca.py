import json
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

import numpy as np
from scipy.io import savemat
import torch

from auth_client import WorkspaceClient
from webapp import services
from webapp.integrations import rmcca
from webapp.integrations.rmcca_engine.data import folds, grid, load_seed, synthetic
from webapp.integrations.rmcca_engine.model import RMCCAAE, correlation
from webapp.main import app
from webapp.routers import rmcca as router


class RMCCATests(unittest.TestCase):
    def test_correlation_matches_whitened_covariance_and_backpropagates(self):
        g = torch.Generator().manual_seed(2)
        a = torch.randn(32, 4, generator=g, dtype=torch.float64, requires_grad=True)
        b = a.detach() + .1 * torch.randn(32, 4, generator=g, dtype=torch.float64)
        cov = torch.cov(torch.cat((a.detach(), b), 1).T)
        cov_a, cov_b = cov[:4, :4] + .001 * torch.eye(4), cov[4:, 4:] + .001 * torch.eye(4)
        cross = cov[:4, 4:]
        expected = torch.trace(torch.linalg.solve(cov_a, cross) @ torch.linalg.solve(cov_b, cross.T)) / 4
        result = correlation(a, b)
        torch.testing.assert_close(result.double(), expected)
        result.backward()
        self.assertTrue(torch.isfinite(a.grad).all())

    def test_forward_and_split(self):
        eeg, eyes, labels, people, sessions, trials, _ = synthetic(4)
        torch.set_num_threads(2)
        model = RMCCAAE()
        outputs = model(torch.from_numpy(grid(eeg[:4])), torch.from_numpy(eyes[:4]))
        torch.testing.assert_close(outputs[0].exp().sum(1), torch.ones(4))
        loss, _ = model.objective(outputs, torch.from_numpy(labels[:4]))
        loss.backward()
        self.assertTrue(all(p.grad is not None and torch.isfinite(p.grad).all() for p in model.parameters()))
        for sid, train, test in folds("loso", people, sessions, trials):
            self.assertNotIn(sid, people[train])
            self.assertEqual(set(people[test]), {sid})
        for sid, train, test in folds("subject-dependent", people, sessions, trials):
            self.assertTrue((trials[train] <= 16).all() and (trials[test] > 16).all())
            self.assertEqual(set(people[train]) | set(people[test]), {sid})

    def test_real_format_mat_pairing_including_rejection_of_misalignment(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            eeg = root / "eeg_feature_smooth" / "1"
            eye = root / "eye_feature_smooth" / "1"
            eeg.mkdir(parents=True)
            eye.mkdir(parents=True)
            for subject in range(1, 16):
                name = f"{subject}_20230101.mat"
                savemat(eeg / name, {f"de_LDS{i}": np.full((62, 2, 5), i) for i in range(1, 25)})
                savemat(eye / name, {f"eye_{i}": np.full((31, 2), i) for i in range(1, 25)})
            x, em, _, _, _, trials, paths = load_seed(root, [1])
            np.testing.assert_array_equal(x[:, 0, 0], trials)
            np.testing.assert_array_equal(em[:, 0], trials)
            self.assertEqual(len(paths), 30)
            savemat(eye / "1_20230101.mat", {"eye_1": np.ones((31, 3))})
            with self.assertRaisesRegex(ValueError, "窗口不匹配"):
                load_seed(root, [1])

    def test_training_page_to_job_and_experiment_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            experiments = root / "experiments"
            experiments.mkdir()
            with (patch.dict(os.environ, {"EEG_DB_PATH": str(root / "test.sqlite3")}),
                  patch.object(services, "ARTIFACTS", root),
                  patch.object(services, "EXPERIMENTS_DIR", experiments),
                  patch.object(rmcca, "EXPERIMENTS_DIR", experiments),
                  patch.object(router, "SEED_IV_DIR", root)):
                client = WorkspaceClient(app)
                page = client.get("/training")
                self.assertEqual(page.status_code, 200)
                self.assertIn('value="rmcca"', page.text)
                self.assertEqual(client.post("/api/integrations/rmcca/run", json={}).status_code, 422)
                response = client.post("/api/integrations/rmcca/run", json={
                    "synthetic": True, "epochs": 1, "max_folds": 1, "device": "cpu"})
                self.assertEqual(response.status_code, 200, response.text)
                job_id = response.json()["job"]["id"]
                until = time.monotonic() + 35
                job = {}
                while time.monotonic() < until:
                    raw = client.get(f"/api/jobs/{job_id}").json()
                    job = raw.get("job", raw)
                    if job.get("status") in {"success", "failed", "error"}:
                        break
                    time.sleep(.15)
                self.assertEqual(job.get("status"), "success", job)
                run_id = job["result"]["run_id"]
                metrics = client.get(f"/api/experiments/{run_id}").json()
                self.assertTrue(metrics["is_demo"])
                self.assertFalse(metrics["protocol"]["full_benchmark"])
                self.assertEqual(metrics["folds"][0]["train_subjects"], ["S02", "S03"])
                html = client.get(f"/api/experiments/{run_id}/report")
                self.assertEqual(html.status_code, 200)
                self.assertIn("仅用于流程验收", html.text)
                meta = json.loads((experiments / run_id / "run_meta.json").read_text(encoding="utf-8"))
                self.assertEqual(meta["environment"]["device"], "cpu")
