"""Performance case fixtures with a CSV source."""

YAML_WITH_FILE = """
specVersion: "1.0"
case:
  name: csv
  data:
    - name: users
      source: users.csv
      strategy: cycle
  steps:
    - name: login
      method: POST
      path: /login
  load:
    model: vus
    vus: 1
    duration: "1s"
  acceptance:
    source: user_confirmed
    confirmed: true
    criteria:
      http_req_failed: ["rate<0.01"]
"""
