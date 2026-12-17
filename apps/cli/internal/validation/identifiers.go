package validation

import (
	"regexp"
)

var idPattern = regexp.MustCompile("^[a-zA-Z0-9_-]{1,64}$")
var requestID = regexp.MustCompile("^[0-9a-fA-F]{8}(-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}$")
var externalAttempt = regexp.MustCompile("^[a-f0-9]{64}$")

func Identifier(s string) bool { return idPattern.MatchString(s) }
func RequestID(s string) bool  { return requestID.MatchString(s) }
func DigestID(s string) bool   { return externalAttempt.MatchString(s) }
