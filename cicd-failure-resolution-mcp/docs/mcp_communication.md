# MCP communication

Messages are JSON-RPC 2.0. Over STDIO the client starts the server as a child
process and they exchange one JSON message per line on stdin and stdout.
Diagnostics go to stderr.

The specification revision `2026-07-28` changed the lifecycle, and SDK 2.x
serves both styles. The messages below were recorded from this server.

## Legacy lifecycle (2025-11-25, used by MCP Inspector 2.20.0 by default here)

```mermaid
sequenceDiagram
    participant C as MCP Client
    participant S as CICD server
    participant D as SQLite
    C->>S: initialize
    S-->>C: version, capabilities, serverInfo
    C->>S: notifications/initialized
    C->>S: tools/list
    S-->>C: four tools with schemas
    C->>S: tools/call analyze_pipeline_logs
    S->>D: INSERT report
    S-->>C: result
    C->>S: close stdin (shutdown)
```

```json
{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-11-25","capabilities":{},"clientInfo":{"name":"demo","version":"1.0"}}}
{"jsonrpc":"2.0","method":"notifications/initialized"}
{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"classify_pipeline_failure","arguments":{"log_content":"Connection refused"}}}
```

## Stateless lifecycle (2026-07-28)

There is no `initialize` handshake. Each request carries its protocol version
and client capabilities in `_meta`; `server/discover` is optional for clients.

```mermaid
sequenceDiagram
    participant C as MCP Client
    participant S as CICD server
    C->>S: server/discover (with _meta)
    S-->>C: supportedVersions, capabilities
    C->>S: tools/call (with _meta)
    S-->>C: result, resultType "complete"
```

```json
{"jsonrpc":"2.0","id":1,"method":"server/discover","params":{"_meta":{"io.modelcontextprotocol/protocolVersion":"2026-07-28","io.modelcontextprotocol/clientCapabilities":{},"io.modelcontextprotocol/clientInfo":{"name":"demo","version":"1.0"}}}}
```

Response to the classification call (text content omitted for length):

```json
{"jsonrpc":"2.0","id":2,"result":{"isError":false,"resultType":"complete","structuredContent":{"failure_category":"Infrastructure Failure","confidence":"medium","matched_rules":["connection-refused"],"evidence":[{"line_number":1,"line":"Connection refused","rule_id":"connection-refused"}]},"_meta":{"io.modelcontextprotocol/serverInfo":{"name":"cicd-failure-resolution-agent","version":"1.0.0"}}}}
```

Reference: <https://modelcontextprotocol.io/specification/2026-07-28/changelog>
