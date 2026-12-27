"""Strkey/contract-id derivation and Stellar CLI isolation (argv + env)."""

import shutil
import subprocess
import tempfile
import unittest

from _support import FAKE_SEED_SHAPE, ZERO_ACCOUNT, TempRepo

from mandate_testnet import strkey
from mandate_testnet.config import TESTNET_PASSPHRASE
from mandate_testnet.errors import ConfigError
from mandate_testnet.stellar_cli import StellarCli, scrubbed_env, scrubbed_names

SALT1 = "00" * 31 + "01"
# Produced by `stellar contract id wasm` (CLI 28.1.0) offline for ZERO_ACCOUNT/SALT1 on Testnet.
CLI_VECTOR = "CAMY4HJFNOIPR7D6SGVPJOE2C55R3FOUPP2YA3Q3H2NT75KJCHB6QYJF"


class Strkey(unittest.TestCase):
    def test_zero_account_roundtrip(self):
        self.assertEqual(strkey.encode("account", bytes(32)), ZERO_ACCOUNT)
        self.assertEqual(strkey.decode("account", ZERO_ACCOUNT), bytes(32))

    def test_checksum_and_prefix_enforced(self):
        self.assertFalse(strkey.is_valid("account", ZERO_ACCOUNT[:-1] + "G"))
        self.assertFalse(strkey.is_valid("contract", ZERO_ACCOUNT))
        self.assertFalse(strkey.is_valid("contract", "C" + "A" * 55))

    def test_seed_never_encoded_or_decoded(self):
        with self.assertRaises(ValueError):
            strkey.encode("seed", bytes(32))
        with self.assertRaises(ValueError):
            strkey.decode("seed", FAKE_SEED_SHAPE)

    def test_contract_id_matches_cli_vector(self):
        self.assertEqual(strkey.contract_id_from_account(TESTNET_PASSPHRASE, ZERO_ACCOUNT, SALT1), CLI_VECTOR)

    def test_contract_id_depends_on_network_and_salt(self):
        other = strkey.contract_id_from_account("Standalone Network ; February 2017", ZERO_ACCOUNT, SALT1)
        self.assertNotEqual(other, CLI_VECTOR)
        self.assertNotEqual(strkey.contract_id_from_account(TESTNET_PASSPHRASE, ZERO_ACCOUNT, "00" * 32), CLI_VECTOR)

    def test_bad_salt(self):
        with self.assertRaises(ValueError):
            strkey.contract_id_from_account(TESTNET_PASSPHRASE, ZERO_ACCOUNT, "xyz")

    @unittest.skipUnless(shutil.which("stellar"), "stellar CLI not installed")
    def test_live_cross_check_with_local_cli_offline(self):
        """Runs the real CLI with an empty temp config dir and an unroutable RPC.
        `contract id wasm` is computed locally; no request leaves the machine."""
        salt = "ab" * 32
        with tempfile.TemporaryDirectory() as cfg_dir:
            out = subprocess.run(
                ["stellar", "contract", "id", "wasm", "--salt", salt, "--source-account", ZERO_ACCOUNT,
                 "--network-passphrase", TESTNET_PASSPHRASE, "--rpc-url", "http://127.0.0.1:9", "--config-dir", cfg_dir],
                capture_output=True, text=True, timeout=30,
                env=scrubbed_env({"PATH": __import__("os").environ["PATH"], "HOME": cfg_dir}),
            )
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(out.stdout.strip(), strkey.contract_id_from_account(TESTNET_PASSPHRASE, ZERO_ACCOUNT, salt))


class CliIsolation(TempRepo):
    def setUp(self):
        super().setUp()
        self.cli = StellarCli(self.cfg(), "stellar", base_env={
            "PATH": "/usr/bin", "HOME": "/home/x", "STELLAR_ACCOUNT": "someone", "STELLAR_NETWORK": "mainnet",
            "SOROBAN_SECRET_KEY": FAKE_SEED_SHAPE, "XDG_CONFIG_HOME": "/elsewhere", "RUST_LOG": "trace", "OTHER": "1"})

    def test_env_is_scrubbed(self):
        env = self.cli.env()
        for name in ("STELLAR_ACCOUNT", "STELLAR_NETWORK", "SOROBAN_SECRET_KEY", "XDG_CONFIG_HOME", "RUST_LOG", "OTHER"):
            self.assertNotIn(name, env)
        self.assertEqual(env["PATH"], "/usr/bin")
        self.assertEqual(env["HOME"], str(self.private.resolve() / "cli-home"), "dedicated HOME, not the user's")
        build = self.cli.env(["contract", "build"])
        self.assertEqual(build["HOME"], "/home/x", "cargo/rustup keep the real HOME for builds")
        self.assertEqual(build["CARGO_NET_OFFLINE"], "true", "builds never fetch crates")

    def test_scrubbed_names_reports_names_only(self):
        names = scrubbed_names({"STELLAR_ACCOUNT": FAKE_SEED_SHAPE, "XDG_SESSION_TYPE": "x", "PATH": "/"})
        self.assertEqual(names, ["STELLAR_ACCOUNT"])

    def test_network_command_gets_isolated_flags(self):
        argv = self.cli.argv(["contract", "fetch", "--id", "CX"])
        self.assertEqual(argv[0], "stellar")
        self.assertIn("--config-dir", argv)
        self.assertEqual(argv[argv.index("--config-dir") + 1], str(self.private.resolve() / "stellar"))
        self.assertFalse(str(argv[argv.index("--config-dir") + 1]).startswith(str(self.root)), "never inside the repository")
        self.assertEqual(argv[argv.index("--network-passphrase") + 1], TESTNET_PASSPHRASE)
        self.assertEqual(argv[argv.index("--rpc-url") + 1], "https://soroban-testnet.stellar.org")
        self.assertIn("--no-cache", argv)
        self.assertNotIn("--network", argv)

    def test_injected_flags_precede_constructor_slop(self):
        argv = self.cli.argv(["contract", "deploy", "--wasm-hash", "a" * 64, "--source-account", "mt7-deployer", "--", "--admin", "x"])
        cut = argv.index("--")
        self.assertLess(argv.index("--rpc-url"), cut)
        self.assertEqual(argv[cut:], ["--", "--admin", "x"])

    def test_secret_or_foreign_identity_as_source_refused(self):
        for bad in (FAKE_SEED_SHAPE, "alice", "abandon abandon about", "G" + "A" * 55):
            with self.assertRaises(ConfigError):
                self.cli.argv(["contract", "invoke", "--source-account", bad])
        with self.assertRaises(ConfigError):
            self.cli.argv(["contract", "invoke", f"--sign-with-key={FAKE_SEED_SHAPE}"])

    def test_plan_cannot_override_injected_network(self):
        for extra in (["--network", "mainnet"], ["--rpc-url=https://x"], ["--config-dir", "/root/.config/stellar"]):
            with self.assertRaises(ConfigError):
                self.cli.argv(["contract", "fetch", *extra])

    def test_forbidden_commands(self):
        for args in (["keys", "secret", "mt7-deployer"], ["keys", "use", "mt7-deployer"], ["network", "use", "testnet"], ["env"]):
            with self.assertRaises(ConfigError):
                self.cli.argv(args)

    def test_rpc_header_goes_to_env_not_argv(self):
        self.make_private(env_text="MT7_RPC_HEADER=X-API-Key: k123\n")
        cli = StellarCli(self.cfg(), "stellar", base_env={"PATH": "/usr/bin"})
        self.assertNotIn("k123", " ".join(cli.argv(["contract", "fetch", "--id", "C"])))
        self.assertEqual(cli.env()["STELLAR_RPC_HEADERS"], "X-API-Key: k123")


if __name__ == "__main__":
    unittest.main()
