"""Independent implementation from Zhu et al., DOI 10.1016/j.knosys.2026.116829."""
import torch
from torch import nn
from torch.nn import functional as F


class Affine(nn.Module):
    def __init__(self, width):
        super().__init__()
        self.scale = nn.Parameter(torch.ones(width))
        self.bias = nn.Parameter(torch.zeros(width))

    def forward(self, x):
        return x * self.scale + self.bias


class ResMLPBlock(nn.Module):
    def __init__(self, width):
        super().__init__()
        self.pre = Affine(width)
        self.token = nn.Linear(4, 4)
        self.post = Affine(width)
        self.channel = nn.Sequential(nn.Linear(width, width * 4), nn.GELU(), nn.Linear(width * 4, width))
        self.token_scale = nn.Parameter(torch.full((width,), .1))
        self.channel_scale = nn.Parameter(torch.full((width,), .1))

    def forward(self, x):
        x = x + self.token(self.pre(x).transpose(1, 2)).transpose(1, 2) * self.token_scale
        return x + self.channel(self.post(x)) * self.channel_scale


def correlation(a, b, ridge=1e-3):
    """Eq. 7–13: trace(T Tᵀ)/d, using equivalent Cholesky whitening.

    Avoids eigenvector gradients when covariance eigenvalues coincide.
    """
    if a.shape != b.shape or len(a) < 2:
        raise ValueError("DCCA requires at least two same-shaped EEG/eye pairs")
    a, b = a.double(), b.double()
    a, b = a - a.mean(0), b - b.mean(0)
    n, d = a.shape
    eye = torch.eye(d, dtype=a.dtype, device=a.device) * ridge
    la = torch.linalg.cholesky(a.T @ a / (n - 1) + eye)
    lb = torch.linalg.cholesky(b.T @ b / (n - 1) + eye)
    cross = torch.linalg.solve_triangular(la, a.T @ b / (n - 1), upper=False)
    white = torch.linalg.solve_triangular(lb, cross.T, upper=False)
    return (white.square().sum() / d).to(torch.float32)


class RMCCAAE(nn.Module):
    def __init__(self, classes=4, eye_dims=31, width=64, latent=16, blocks=2):
        super().__init__()
        self.patch = nn.Conv2d(5, width, kernel_size=16, stride=16)
        self.resmlp = nn.Sequential(*(ResMLPBlock(width) for _ in range(blocks)))
        self.eeg = nn.Linear(width, eye_dims)
        self.eye = nn.Sequential(nn.Linear(eye_dims, 64), nn.GELU(), nn.Linear(64, eye_dims))

        def mlp(inp, out):
            return nn.Sequential(nn.Linear(inp, 64), nn.GELU(), nn.Linear(64, out))

        self.encoders = nn.ModuleList([mlp(eye_dims, latent), mlp(eye_dims, latent)])
        self.decoders = nn.ModuleList([mlp(latent, eye_dims), mlp(latent, eye_dims)])
        self.fusion_weights = nn.Parameter(torch.zeros(2))
        self.enc_class = nn.Linear(latent, classes)
        self.dec_class = nn.Linear(2 * eye_dims, classes)

    def eeg_features(self, eeg):
        tokens = self.patch(eeg).flatten(2).transpose(1, 2)
        return self.eeg(self.resmlp(tokens).mean(1))

    def eeg_only(self, eeg):
        return self.enc_class(self.encoders[0](self.eeg_features(eeg))).log_softmax(1)

    def forward(self, eeg, eye):
        x, y = self.eeg_features(eeg), self.eye(eye)
        a, b = self.encoders[0](x), self.encoders[1](y)
        rx, ry = self.decoders[0](a), self.decoders[1](b)
        w = self.fusion_weights.softmax(0)
        enc = self.enc_class(w[0] * a + w[1] * b).log_softmax(1)
        dec = self.dec_class(torch.cat((rx, ry), dim=1)).log_softmax(1)
        pred = torch.logaddexp(enc, dec) - 0.6931471805599453
        return pred, (a, b), (x, y), (rx, ry)

    def objective(self, outputs, target):
        pred, (a, b), (x, y), (rx, ry) = outputs
        corr = correlation(a, b)
        re = F.l1_loss(rx, x) + F.l1_loss(ry, y)
        ce = F.nll_loss(pred, target)
        return ce + .01 * (1 - corr) + .001 * re, (ce.detach(), corr.detach(), re.detach())
