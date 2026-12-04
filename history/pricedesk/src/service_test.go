package main

import (
	"context"
	"encoding/json"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestAdapters(t *testing.T) {
	for _, provider := range []string{"openai", "local"} {
		t.Run(provider, func(t *testing.T) {
			server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
				var input map[string]any
				if r.Method != "POST" || json.NewDecoder(r.Body).Decode(&input) != nil {
					t.Error("invalid request")
				}
				if provider == "openai" {
					if r.Header.Get("Authorization") != "Bearer test-only" || input["store"] != false || input["input"] != "{}" {
						t.Error("invalid OpenAI request")
					}
					io.WriteString(w, `{"status":"completed","output":[{"type":"message","content":[{"type":"output_text","text":"解读"}]}]}`)
				} else {
					if r.Header.Get("Authorization") != "" || input["stream"] != false || len(input["messages"].([]any)) != 2 {
						t.Error("invalid local request")
					}
					io.WriteString(w, `{"done":true,"message":{"content":"解读"}}`)
				}
			}))
			defer server.Close()
			var result string
			var err error
			if provider == "local" {
				result, err = localExplain(context.Background(), server.Client(), server.URL, localModel, "{}")
			} else {
				result, err = explain(context.Background(), server.Client(), server.URL, "test-only", defaultModel, "{}")
			}
			if err != nil || result != "解读" {
				t.Fatal(result, err)
			}
		})
	}
}
func TestErrorsAndSave(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) { w.WriteHeader(401) }))
	defer server.Close()
	if _, e := explain(context.Background(), server.Client(), server.URL, "test-only", defaultModel, "{}"); e == nil || !strings.Contains(e.Error(), "认证") {
		t.Fatal(e)
	}
	dir := t.TempDir()
	s := service{dir: dir, provider: "local", model: localModel}
	if _, err := s.configure("openai", "", defaultModel); err == nil {
		t.Fatal("missing key accepted")
	}
	if _, err := s.configure("openai", "test-only", defaultModel); err != nil {
		t.Fatal(err)
	}
	for _, val := range []string{"甲", "乙"} {
		raw := `{"data":{"name":"` + val + `"},"review":false}`
		if e := s.save(raw); e != nil {
			t.Fatal(e)
		}
		loaded, e := s.load()
		if e != nil || loaded.Product != raw {
			t.Fatal(loaded, e)
		}
	}
	data, e := os.ReadFile(filepath.Join(dir, "product.json"))
	if e != nil || strings.Contains(string(data), "test-only") {
		t.Fatal("credential persisted", e)
	}
}
