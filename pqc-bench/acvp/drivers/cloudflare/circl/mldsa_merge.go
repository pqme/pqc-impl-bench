// Command mldsa_merge combines the three parameter-package response fragments.
package main

import (
	"encoding/json"
	"fmt"
	"os"
)

type document struct {
	VsID       int               `json:"vsId"`
	TestGroups []json.RawMessage `json:"testGroups"`
}

type groupID struct {
	TgID int `json:"tgId"`
}

func fail(format string, args ...any) {
	fmt.Fprintf(os.Stderr, "ACVP driver: "+format+"\n", args...)
	os.Exit(1)
}

func readDocument(path string) document {
	raw, err := os.ReadFile(path)
	if err != nil {
		fail("read %s: %v", path, err)
	}
	var value document
	if err := json.Unmarshal(raw, &value); err != nil {
		fail("decode %s: %v", path, err)
	}
	return value
}

func main() {
	if len(os.Args) != 5 {
		fail("usage: mldsa_merge <prompt> <mldsa44> <mldsa65> <mldsa87>")
	}
	prompt := readDocument(os.Args[1])
	groups := make(map[int]json.RawMessage)
	for _, path := range os.Args[2:] {
		fragment := readDocument(path)
		if fragment.VsID != prompt.VsID {
			fail("%s has vsId %d, expected %d", path, fragment.VsID, prompt.VsID)
		}
		for _, raw := range fragment.TestGroups {
			var id groupID
			if err := json.Unmarshal(raw, &id); err != nil {
				fail("decode test group in %s: %v", path, err)
			}
			if _, exists := groups[id.TgID]; exists {
				fail("duplicate tgId %d", id.TgID)
			}
			groups[id.TgID] = raw
		}
	}

	out := document{VsID: prompt.VsID}
	for _, raw := range prompt.TestGroups {
		var id groupID
		if err := json.Unmarshal(raw, &id); err != nil {
			fail("decode prompt test group: %v", err)
		}
		if response, ok := groups[id.TgID]; ok {
			out.TestGroups = append(out.TestGroups, response)
		}
	}
	if err := json.NewEncoder(os.Stdout).Encode(out); err != nil {
		fail("encode response: %v", err)
	}
}
