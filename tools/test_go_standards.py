"""Go guidance covers runtime behaviour, and its examples compile and behave (FEAT-go-standards).

The Go checks are skipped when no Go 1.25+ toolchain is present; they need no network and no modules.
"""

import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

GO = Path(__file__).resolve().parent.parent / "skills/code-standards/go"
SKILL = GO / "SKILL.md"
CONCURRENCY = GO / "references/concurrency.md"
PRODUCTION = GO / "references/production.md"
LAYERS = GO / "references/layers-and-pragmatism.md"
PATTERNS = GO / "references/patterns-and-testing.md"
EXAMPLES = {
    "fanout/fanout.go",
    "fanout/fanout_test.go",
    "server/server.go",
    "api/api.go",
    "api/bench_test.go",
}
GO_ENV = {
    **os.environ,
    "GOTOOLCHAIN": "local",
    "GOPROXY": "off",
    "GOFLAGS": "",
    "GOWORK": "off",
    "GOENV": "off",
    "GO111MODULE": "on",
}

FANOUT_CHECK = """package fanout

import (
	"context"
	"errors"
	"sync/atomic"
	"testing"
	"time"
)

func TestLimit(t *testing.T) {
	var now, max atomic.Int64
	err := Each(t.Context(), make([]int, 40), 3, func(context.Context, int) error {
		n := now.Add(1)
		for m := max.Load(); n > m && !max.CompareAndSwap(m, n); m = max.Load() {
		}
		time.Sleep(time.Millisecond)
		now.Add(-1)
		return nil
	})
	if err != nil || max.Load() > 3 {
		t.Fatalf("err %v, ran %d at once", err, max.Load())
	}
}

func TestParentCancelledAfterAllWorkIsDone(t *testing.T) {
	ctx, cancel := context.WithCancel(t.Context())
	if err := Each(ctx, []int{1}, 1, func(context.Context, int) error { cancel(); return nil }); err != nil {
		t.Fatalf("all work finished, got %v", err)
	}
}

func TestRealErrorSurvivesParentCancel(t *testing.T) {
	ctx, cancel := context.WithCancel(t.Context())
	boom := errors.New("boom")
	err := Each(ctx, []int{1}, 1, func(context.Context, int) error { cancel(); return boom })
	if !errors.Is(err, boom) {
		t.Fatalf("got %v", err)
	}
}

func TestSkippedItemsReportTheCause(t *testing.T) {
	why := errors.New("why")
	ctx, cancel := context.WithCancelCause(t.Context())
	cancel(why)
	if err := Each(ctx, []int{1}, 1, func(context.Context, int) error { return nil }); !errors.Is(err, why) {
		t.Fatalf("got %v", err)
	}
}
"""

SERVER_CHECK = """package server

import (
	"context"
	"net"
	"net/http"
	"testing"
	"time"
)

func TestStartFailure(t *testing.T) {
	l, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Skip(err)
	}
	defer l.Close()
	ctx, cancel := context.WithTimeout(t.Context(), 5*time.Second)
	defer cancel()
	if err := Run(ctx, &http.Server{Addr: l.Addr().String()}, time.Second); err == nil {
		t.Fatal("a busy port was not reported")
	}
}

func TestCleanStop(t *testing.T) {
	ctx, cancel := context.WithCancel(t.Context())
	time.AfterFunc(50*time.Millisecond, cancel)
	if err := Run(ctx, &http.Server{Addr: "127.0.0.1:0"}, time.Second); err != nil {
		t.Fatal(err)
	}
}
"""

API_CHECK = """package api

import (
	"errors"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

func decode(body string) error {
	var dst struct{ N int }
	r := httptest.NewRequest("POST", "/", strings.NewReader(body))
	return DecodeJSON(httptest.NewRecorder(), r, 100, &dst)
}

func TestOversizeIsRecognizable(t *testing.T) {
	for _, body := range []string{"{\\"n\\":1}" + strings.Repeat(" ", 300), strings.Repeat(" ", 300)} {
		var tooBig *http.MaxBytesError
		if err := decode(body); !errors.As(err, &tooBig) {
			t.Fatalf("got %v", err)
		}
	}
	if err := decode("{\\"n\\":1}  "); err != nil {
		t.Fatal(err)
	}
}

func TestServerTimeouts(t *testing.T) {
	s := NewServer("", nil)
	if s.ReadHeaderTimeout <= 0 || s.ReadTimeout <= 0 || s.WriteTimeout <= 0 || s.IdleTimeout <= 0 {
		t.Fatalf("%+v", s)
	}
}
"""


def flat(path):
    return " ".join(path.read_text(encoding="utf-8").split())


def examples():
    found = {}
    for source in (CONCURRENCY, PRODUCTION):
        text = source.read_text(encoding="utf-8")
        found.update(re.findall(r"```go\n// file: (\S+)\n(.*?)```", text, re.DOTALL))
    return found


def go_minor():
    if not shutil.which("go"):
        return 0
    out = subprocess.run(
        ["go", "env", "GOVERSION"],
        capture_output=True,
        text=True,
        env=GO_ENV,
        check=False,
    ).stdout
    found = re.match(r"go1\.(\d+)", out)
    return int(found.group(1)) if found else 0


class GoStandardsTests(unittest.TestCase):
    def assert_phrases(self, path, phrases):
        body = flat(path)
        for phrase in phrases:
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, body)

    def test_references_are_routed_from_the_skill(self):
        self.assert_phrases(
            SKILL,
            (
                "references/concurrency.md",
                "references/production.md",
                "the `go` line in `go.mod` decides which features",
                "only where the service has those layers",
                "a CLI or small tool without them",
            ),
        )

    def test_one_checklist(self):
        self.assertNotIn("- [ ]", PATTERNS.read_text(encoding="utf-8"))
        general = flat(SKILL).split("**General**")[1].split("**Runtime**")[0]
        self.assertNotIn("use case", general)
        self.assertNotIn("composition root", general)

    def test_older_examples_follow_the_new_rules(self):
        body = flat(LAYERS)
        self.assertNotIn("Server{Addr: cfg.Addr, Handler: mux}", body)
        self.assertNotIn("json.NewDecoder(r.Body)", body)
        self.assertRegex(
            body, r"if err := server\.Run\([^{]*err != nil \{ log\.Fatal\(err\) \}"
        )
        self.assertIn("signal.NotifyContext(", body)
        self.assertIn(
            "The relay claims rows in one short transaction, publishes after it commits, and marks each "
            "row in another only after the broker confirms it; it never publishes while a database "
            "transaction is open. Delivery is at-least-once, so consumers deduplicate.",
            body,
        )
        self.assertIn(
            "`code-standards/rabbitmq/SKILL.md` §10; fence stale workers as in `python/references/workers.md` §4.",
            body,
        )
        self.assertIn("For non-critical events, publish only after", body)

    def test_concurrency_rules(self):
        self.assert_phrases(
            CONCURRENCY,
            (
                "the sender closes, exactly once",
                "reports only races that the executed code paths hit",
                "not proof of race freedom",
                "says nothing about deadlocks or leaks",
                "classify with `ctx.Err()`",
                "`Cause` may not match",
                "a write concurrent with any other access",
                "only notifies",
                "`Close` does not wait for handlers",
                "`do` must not panic",
                "`golang.org/x/sync/errgroup`",
                "| `context.WithoutCancel`, `context.AfterFunc` | 1.21 |",
                "| `t.Context()` | 1.24 |",
                "| `sync.WaitGroup.Go` | 1.25 |",
                "| `testing/synctest.Test` | 1.25 |",
            ),
        )

    def test_production_rules(self):
        self.assert_phrases(
            PRODUCTION,
            (
                "`go vet ./...`",
                "`go test -race ./...`",
                "`go test -shuffle=on ./...`",
                "`go mod tidy -diff` (Go 1.23; reports, changes nothing)",
                "`go mod verify`",
                "`govulncheck ./...`",
                "never counts as PASS",
                "needs cgo except on macOS",
                "it is not proof that anything was checked",
                "never `InsecureSkipVerify: true`",
                "`crypto/rand` (`rand.Text`, Go 1.24), never `math/rand`",
                "`os.OpenRoot` (Go 1.24)",
                "does not stop bind mounts",
                "`*http.MaxBytesError` to 413",
                "limit+1",
                "Check authorization",
                "`benchstat`",
                "`log/slog`",
                "`func FuzzXxx(f *testing.F)`",
            ),
        )

    def test_evals_have_expectations(self):
        data = json.loads((GO / "evals/evals.json").read_text(encoding="utf-8"))
        self.assertGreaterEqual(len(data["evals"]), 8)
        for case in data["evals"]:
            with self.subTest(case=case["id"]):
                self.assertGreaterEqual(len(case["expectations"]), 3)

    def test_example_set(self):
        self.assertEqual(set(examples()), EXAMPLES)

    @unittest.skipIf(go_minor() < 25, "needs Go 1.25 or later")
    def test_examples_compile_and_behave(self):
        with tempfile.TemporaryDirectory() as tmp:
            files = {
                **examples(),
                "go.mod": "module example.test/x\n\ngo 1.25\n",
                "fanout/check_test.go": FANOUT_CHECK,
                "server/check_test.go": SERVER_CHECK,
                "api/check_test.go": API_CHECK,
            }
            for name, code in files.items():
                target = Path(tmp) / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(code, encoding="utf-8", newline="\n")
            for command in (
                ["go", "vet", "./..."],
                ["go", "test", "-timeout=120s", "./..."],
            ):
                run = subprocess.run(
                    command,
                    cwd=tmp,
                    env=GO_ENV,
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(run.returncode, 0, run.stdout + run.stderr)


if __name__ == "__main__":
    unittest.main()
