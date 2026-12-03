# Testing gates, security, dependencies, performance and operations in Go

Load this when finishing Go work for production, reviewing it, or setting up CI. General security
method: `zeno-stack/zeno-security-review`. Database and broker rules stay with their owners.

<!-- untrusted-input: not-applicable — guidance for writing Go; the reference itself reads no outside content -->

## 1. Quality gates

Report each gate as **PASS**, **FAIL**, **NOT RUN** (with the reason), **BLOCKED** (what is missing) or
**NOT APPLICABLE**. A command that did not run never counts as PASS. Do not install a missing tool or
change `go.mod` to make a gate run; report it.

| Tier | Commands |
|---|---|
| Local, every change | `gofmt -l .` (must print nothing), `go build ./...`, `go vet ./...`, `go test ./...` |
| Pull request | `go test -race ./...`, `go test -shuffle=on ./...`, `go mod tidy -diff` (Go 1.23; reports, changes nothing), `go mod verify`, the project's linter (`golangci-lint run` or `staticcheck ./...`) |
| Security | `govulncheck ./...` |
| Extended, scheduled | Fuzz targets, benchmarks, integration tests against real services |

`go test` runs only a subset of vet checks, so `go vet` stays a separate gate. `-race` needs cgo except on macOS, and
a supported platform; otherwise it is BLOCKED. Use the linter configuration the project already has.

## 2. Tests

- Test behaviour and error paths; fix a defect with a regression test that fails first. Coverage shows
  what never ran; it is not proof that anything was checked.
- Table-driven subtests; `t.Helper` in helpers; `t.Cleanup` for teardown; `t.Parallel` only without
  shared mutable state. `t.Setenv` and `t.Chdir` cannot be used in parallel tests.
- No arbitrary sleeps: use `testing/synctest` (`concurrency.md` §6) or wait on a channel.
- HTTP: `httptest`. Databases and brokers: a real instance, since a mock does not validate SQL.
- Fuzz parsers and decoders of untrusted input with `func FuzzXxx(f *testing.F)`, seeded with `f.Add`;
  keep the failing inputs that `testdata/fuzz` records.
- Nil is part of the contract: a nil map reads but panics on write, and an interface holding a typed
  nil pointer is not `== nil`, so return a literal `nil` for "no error".

## 3. Security

- SQL: placeholders only; allowlist identifiers that cannot be bound.
- Commands: `exec.CommandContext` with separate arguments, never `sh -c` with input in it.
- Files named by input: `os.OpenRoot` (Go 1.24) keeps paths and symlinks inside one directory; it
  does not stop bind mounts, device files or `/proc` entries inside it. Before 1.24, use
  `filepath.IsLocal` and know that it does not stop symlink escapes. Check authorization for the named
  object too; a safe path is not a permitted one.
- Outbound URLs from input: allowlist hosts and check the resolved address when dialing, including
  redirects (SSRF).
- Randomness for secrets: `crypto/rand` (`rand.Text`, Go 1.24), never `math/rand`. Compare secrets with
  `crypto/subtle.ConstantTimeCompare`.
- TLS: never `InsecureSkipVerify: true` outside a test.
- HTML: `html/template`, not `text/template`.
- `unsafe` and cgo need a stated reason and a review of memory ownership.
- Treat `GOPRIVATE`, `GONOSUMDB` and `GOFLAGS=-mod=mod` changes in CI as supply-chain changes.

Bound what a client can make the server do:

```go
// file: api/api.go
// Package api shows safe HTTP server defaults.
package api

import (
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"time"
)

// NewServer sets the timeouts that net/http leaves off. Tune them per service; a streaming endpoint
// sets its own deadlines with http.ResponseController.
func NewServer(addr string, h http.Handler) *http.Server {
	return &http.Server{
		Addr:              addr,
		Handler:           h,
		ReadHeaderTimeout: 5 * time.Second,
		ReadTimeout:       15 * time.Second,
		WriteTimeout:      30 * time.Second,
		IdleTimeout:       60 * time.Second,
	}
}

// DecodeJSON reads exactly one JSON value of at most limit bytes into dst. On error dst may be partly
// written. JSON null leaves dst unchanged, and an empty body returns io.EOF.
func DecodeJSON(w http.ResponseWriter, r *http.Request, limit int64, dst any) error {
	dec := json.NewDecoder(http.MaxBytesReader(w, r.Body, limit))
	dec.DisallowUnknownFields()
	if err := dec.Decode(dst); err != nil {
		return err
	}
	err := dec.Decode(new(json.RawMessage))
	if errors.Is(err, io.EOF) {
		return nil
	}
	var tooBig *http.MaxBytesError
	if errors.As(err, &tooBig) {
		return err
	}
	return errors.New("body must hold one JSON value")
}
```

The handler must answer: map `*http.MaxBytesError` to 413 and other decode errors to 400. Duplicate keys
are accepted (the last one wins).

Outbound: reuse one `http.Client` with a `Timeout` (the default client has none), close every response
body, and bound how much of it is read: `io.LimitReader` truncates silently, so read limit+1 bytes and
reject when all of them arrive.

## 4. Dependencies

- Prefer the standard library when it is enough. A new dependency needs a reason, a licence check and
  a look at what it pulls in (`go mod graph`).
- The `go` line in `go.mod` is the language version you may use; check it before using a newer API.
  A newer toolchain still builds newer standard-library calls; `go vet` is what reports them.
- Commit `go.sum`. Do not upgrade, add or tidy modules during a review.
- `govulncheck` reports called vulnerable symbols; a finding in code that is never called still gets
  recorded, not ignored.

## 5. Performance

Measure first, change one thing, measure again, and keep the result only if it matters to a user.

- Benchmarks use `for b.Loop()` (Go 1.24; older: `for range b.N` from 1.22, or a counted loop). Run
  `go test -run='^$' -bench=. -benchmem -count=10` before and after and compare with `benchstat`.
- Profile CPU, heap, allocs, goroutine, mutex and block with `pprof`; use `go tool trace` for
  scheduling and latency. Mutex and block profiles are off until `runtime.SetMutexProfileFraction` and
  `runtime.SetBlockProfileRate` enable them.
- Serve `net/http/pprof` only on an internal, access-controlled listener; importing it registers
  handlers on the default mux.
- Pools: set `SetMaxOpenConns`, idle and lifetime limits from the database's capacity; the
  `database/sql` default is unlimited open connections.
- Never state a speedup without the benchmark output.

```go
// file: api/bench_test.go
package api

import (
	"net/http/httptest"
	"strings"
	"testing"
)

func TestDecodeJSON_RejectsWhatItShould(t *testing.T) {
	for name, body := range map[string]string{
		"two values":    `{"n":1}{"n":2}`,
		"unknown field": `{"m":1}`,
		"too large":     `{"n":1}` + strings.Repeat(" ", 200),
	} {
		t.Run(name, func(t *testing.T) {
			var dst struct{ N int }
			r := httptest.NewRequest("POST", "/", strings.NewReader(body))
			if err := DecodeJSON(httptest.NewRecorder(), r, 100, &dst); err == nil {
				t.Fatal("accepted")
			}
		})
	}
}

func BenchmarkDecodeJSON(b *testing.B) {
	for b.Loop() {
		var dst struct{ N int }
		r := httptest.NewRequest("POST", "/", strings.NewReader(`{"n":1}`))
		if err := DecodeJSON(httptest.NewRecorder(), r, 100, &dst); err != nil {
			b.Fatal(err)
		}
	}
}
```

## 6. Operations

- Log with `log/slog` as structured key-values; pass request IDs; never log secrets or whole bodies.
  Handle an error or return it, not both, so one failure produces one log line.
- Validate configuration at start and fail before serving. Readiness reflects dependencies; liveness
  does not, or an outage restarts every replica.
- Retry only idempotent operations, with a cap, exponential backoff, jitter and the caller's deadline.
- Metrics need bounded label values. Add tracing when requests cross services.
- Shutdown order and timeouts: `concurrency.md` §5.
