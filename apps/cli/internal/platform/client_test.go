package platform

import "testing"

func TestOrigin(t *testing.T) {
	for _, site := range []string{"http://remote.example", "https://user@remote.example", "https://remote.example/v1", "https://localhost?secret=x"} {
		if ValidSite(site) {
			t.Fatal(site)
		}
	}
}
