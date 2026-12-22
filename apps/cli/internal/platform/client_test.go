package platform

import (
	"net/http"
	"net/http/httptest"
	"testing"
)

func TestOrigin(t *testing.T) {
	for _, site := range []string{"https://example.org:", "https://example.org:0", "http://[::1]:65536", "http://remote.example", "https://user@remote.example", "https://remote.example/v1", "https://localhost?secret=x"} {
		if ValidSite(site) {
			t.Fatal(site)
		}
	}
}

func TestInvalidJSONDoesNotSendEmptyPost(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(http.ResponseWriter, *http.Request) { t.Error("unexpected network request") }))
	defer server.Close()
	if _, status := (Client{Site: server.URL}).Call("/v1/agent/test", "", make(chan int)); status != 2 {
		t.Fatal(status)
	}
}
