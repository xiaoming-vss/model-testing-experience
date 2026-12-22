package credentials

import (
	"strings"
	"testing"
)

func TestTokenRequiresOneNonemptyCredential(t *testing.T) {
	for _, suffix := range []string{"", "a b", "a\nb", "a\x00b"} {
		if _, ok := (Store{}).Token(strings.NewReader("mtx_pat_" + suffix)); ok || ValidDeviceToken("mtx_device_"+suffix) {
			t.Fatalf("accepted %q", suffix)
		}
	}
	if token, ok := (Store{}).Token(strings.NewReader("mtx_pat_example\r\n")); !ok || token != "mtx_pat_example" || !ValidDeviceToken("mtx_device_example") {
		t.Fatal("valid token rejected")
	}
}
