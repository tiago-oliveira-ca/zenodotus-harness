# Concurrency, context and shutdown in Go

Load this for any Go code that starts a goroutine, uses a channel, mutex or atomic, propagates a
`context.Context`, or must stop cleanly. Sources: the Go memory model, the `sync`, `context` and
`net/http` package docs. The domain layer stays synchronous (see `patterns-and-testing.md` §2).

<!-- untrusted-input: not-applicable — guidance for writing Go; the reference itself reads no outside content -->

## 1. Choose the simplest tool

Prefer a synchronous function: the caller can always add `go`. Then:

| Need | Use |
|---|---|
| Protect shared state | `sync.Mutex` next to the fields it guards; `RWMutex` only when a benchmark shows readers contend |
| One counter or flag | `sync/atomic` types; never mix atomic and plain access to the same variable |
| Hand over ownership of a value, or signal | Channel |
| Wait for several tasks | `sync.WaitGroup` |
| Wait, stop on the first error, limit concurrency | `golang.org/x/sync/errgroup` (`WithContext`, `SetLimit`) if the module already accepts the dependency; otherwise the example in §3 |

## 2. Every goroutine has an owner

Before writing `go`, name: who starts it, what makes it stop, who waits for it, and where its error
goes. If one answer is missing, it is a **goroutine leak** or a lost error waiting to happen.

- A goroutine blocked on a send or receive that nobody will complete never ends. Select on
  `ctx.Done()` beside every blocking channel operation in a long-lived goroutine.
- Recover only at a boundary that can report the failure. A panic in any goroutine ends the process;
  a `recover` in the parent does not catch it.
- Bound the number of goroutines started from input size, and bound queues. An unbounded queue hides
  overload until memory runs out; a full one must block, drop or reject on purpose.
- **Channels:** the sender closes, exactly once, and only when receivers need to know. With several
  senders, one coordinator closes after waiting for them. Sending on a closed channel panics; a
  receive from a nil channel blocks forever.
- **Mutexes:** hold them briefly, never across I/O or a callback, and never copy a value that
  contains one. Take several locks in one documented order; the opposite order is a **deadlock**.
- A map is not safe for a write concurrent with any other access, reads included. A slice header or interface value shared without
  synchronization is a **data race** even when it "only" gets replaced.

## 3. Bounded fan-out

```go
// file: fanout/fanout.go
// Package fanout runs bounded concurrent work.
package fanout

import (
	"context"
	"errors"
	"sync"
)

// Each calls do for every item, at most limit at a time, and returns after every started call has
// finished. The first error from do cancels the rest and is returned. If ctx ends first, the items not
// yet started are skipped and Each returns the cause; if nothing was skipped, it returns nil.
func Each[T any](ctx context.Context, items []T, limit int, do func(context.Context, T) error) error {
	if limit < 1 {
		return errors.New("fanout: limit must be at least 1")
	}
	ctx, cancel := context.WithCancel(ctx)
	defer cancel()

	slots := make(chan struct{}, limit)
	var (
		wg    sync.WaitGroup
		once  sync.Once
		first error
	)
	skipped := false
	for _, item := range items {
		select {
		case slots <- struct{}{}:
		case <-ctx.Done():
		}
		if ctx.Err() != nil {
			skipped = true
			break
		}
		wg.Go(func() { // Go 1.25; before that: wg.Add(1) and defer wg.Done()
			defer func() { <-slots }()
			if err := do(ctx, item); err != nil {
				once.Do(func() { first = err; cancel() })
			}
		})
	}
	wg.Wait()
	if first == nil && skipped {
		return context.Cause(ctx)
	}
	return first
}
```

`do` must not panic: a panic in any goroutine ends the process. `do` must return when its context ends; nothing can stop a call that ignores it.

## 4. Context

- First parameter, named `ctx`; not stored in a struct; never nil.
- Derive, do not replace: `context.Background()` inside request handling drops the caller's deadline
  and cancellation. For work that must outlive the request, use `context.WithoutCancel(ctx)` **plus a
  new timeout**, and give that goroutine an owner.
- Always `defer cancel()` on a derived context, and put a deadline on every network or database call.
- Values carry request-scoped data (trace or request IDs) under an unexported key type, never
  dependencies or optional parameters.
- Log `context.Cause(ctx)` and classify with `ctx.Err()` (`context.Canceled` or
  `context.DeadlineExceeded`). `Cause` may not match those sentinels when a custom cause was set.
  Cancellation by the caller is usually not an error to alert on.

## 5. Start and stop a server

```go
// file: server/server.go
// Package server runs an HTTP server until its context ends.
package server

import (
	"context"
	"errors"
	"net/http"
	"time"
)

// Run serves until ctx is cancelled, then drains for at most grace. Nothing else may call srv.Shutdown
// or srv.Close: Run would report http.ErrServerClosed as a failure.
func Run(ctx context.Context, srv *http.Server, grace time.Duration) error {
	serveErr := make(chan error, 1) // buffered: the goroutine can always finish
	go func() { serveErr <- srv.ListenAndServe() }()

	select {
	case err := <-serveErr: // could not start, or died early
		return err
	case <-ctx.Done():
	}

	drainCtx, cancel := context.WithTimeout(context.WithoutCancel(ctx), grace)
	defer cancel()
	if err := srv.Shutdown(drainCtx); err != nil {
		return errors.Join(err, srv.Close()) // deadline passed: force connections closed
	}
	if err := <-serveErr; !errors.Is(err, http.ErrServerClosed) {
		return err
	}
	return nil
}
```

Create `ctx` in `main` with `signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)`
and call its `stop` when shutdown begins, so a second signal ends the process. Keep `grace` below the
platform's kill timeout. `Shutdown` does not wait for hijacked connections (WebSockets), and
`RegisterOnShutdown` only notifies: track those connections and wait for them yourself. After a clean
drain, stop background workers, then close the database pool. After a missed deadline handlers may
still be running, because `Close` does not wait for handlers; let the process exit.

## 6. Verify

- Run `go test -race ./...`. The race detector reports only races that the executed code paths hit; a
  clean run is not proof of race freedom, and it says nothing about deadlocks or leaks.
- Test time and cancellation without sleeping. `testing/synctest` (Go 1.25) runs goroutines in a
  bubble with a fake clock and fails when the bubble deadlocks:

```go
// file: fanout/fanout_test.go
package fanout

import (
	"context"
	"errors"
	"testing"
	"testing/synctest"
	"time"
)

func TestEach_FirstErrorCancelsTheRest(t *testing.T) {
	synctest.Test(t, func(t *testing.T) {
		boom := errors.New("boom")
		start := time.Now()
		err := Each(t.Context(), []int{0, 1, 2}, 2, func(ctx context.Context, n int) error {
			if n == 0 {
				return boom
			}
			select {
			case <-time.After(time.Hour):
				return nil
			case <-ctx.Done():
				return ctx.Err()
			}
		})
		if !errors.Is(err, boom) {
			t.Fatalf("got %v, want %v", err, boom)
		}
		if waited := time.Since(start); waited != 0 {
			t.Fatalf("kept working for %v after the error", waited)
		}
	})
}
```

- Profile contention with the mutex and block profiles and goroutine growth with the goroutine
  profile (`production.md` §5) before changing a locking scheme.

## Version notes

| Feature | First in |
|---|---|
| `context.WithoutCancel`, `context.AfterFunc` | 1.21 |
| Per-iteration loop variables (modules declaring `go 1.22`+) | 1.22 |
| `t.Context()` | 1.24 |
| `sync.WaitGroup.Go` | 1.25 |
| `testing/synctest.Test` | 1.25 |

Below 1.22, copy the loop variable before capturing it in a goroutine.
