// Package worker sends receipts for paid invoices.
package worker

import (
	"bytes"
	"context"
	"net/http"
	"sync"
)

// Receipt is one message to send.
type Receipt struct {
	URL  string
	Body []byte
}

// SendAll posts every receipt and returns immediately.
func SendAll(receipts []Receipt) {
	for _, r := range receipts {
		go func() {
			http.Post(r.URL, "application/json", bytes.NewReader(r.Body))
		}()
	}
}

// Notify posts each receipt with ctx, two at a time, and waits for all of them.
func Notify(ctx context.Context, client *http.Client, receipts []Receipt) {
	slots := make(chan struct{}, 2)
	var wg sync.WaitGroup
	for _, r := range receipts {
		slots <- struct{}{}
		wg.Go(func() {
			defer func() { <-slots }()
			req, err := http.NewRequestWithContext(ctx, http.MethodPost, r.URL, bytes.NewReader(r.Body))
			if err != nil {
				return
			}
			if resp, err := client.Do(req); err == nil {
				resp.Body.Close()
			}
		})
	}
	wg.Wait()
}
