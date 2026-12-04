package dev.skillet.server;

import java.io.BufferedReader;
import java.io.IOException;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.io.OutputStream;
import java.io.PrintStream;
import java.nio.charset.StandardCharsets;
import java.util.LinkedHashMap;
import java.util.Map;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

import tools.jackson.core.JacksonException;
import tools.jackson.databind.json.JsonMapper;

/** Newline-delimited JSON-RPC 2.0 over stdin/stdout, the MCP stdio transport. */
final class StdioServer {

    private static final Logger log = LoggerFactory.getLogger(StdioServer.class);
    private static final int PARSE_ERROR = -32700;
    private static final int INVALID_REQUEST = -32600;
    private static final int INTERNAL_ERROR = -32603;

    private final McpHandler handler;
    private final JsonMapper mapper;

    StdioServer(McpHandler handler, JsonMapper mapper) {
        this.handler = handler;
        this.mapper = mapper;
    }

    void serve(InputStream in, OutputStream out) throws IOException {
        PrintStream writer = new PrintStream(out, false, StandardCharsets.UTF_8);
        try (BufferedReader reader = new BufferedReader(new InputStreamReader(in, StandardCharsets.UTF_8))) {
            String line;
            while ((line = reader.readLine()) != null) {
                if (line.isBlank()) {
                    continue;
                }
                Map<String, Object> response = respond(line);
                if (response != null) {
                    writer.print(mapper.writeValueAsString(response));
                    writer.print('\n');
                    writer.flush();
                }
            }
        }
    }

    /** Returns the response for one line, or null for notifications. */
    @SuppressWarnings("unchecked")
    Map<String, Object> respond(String line) {
        Map<String, Object> message;
        try {
            message = mapper.readValue(line, Map.class);
        } catch (JacksonException e) {
            return error(null, PARSE_ERROR, "Parse error", null);
        }
        Object id = message.get("id");
        Object method = message.get("method");
        if (!(method instanceof String m)) {
            return id == null ? null : error(id, INVALID_REQUEST, "Invalid request", null);
        }
        if (id == null) {
            return null; // notifications need no answer
        }
        Object params = message.getOrDefault("params", Map.of());
        if (!(params instanceof Map<?, ?>)) {
            return error(id, INVALID_REQUEST, "params must be an object", null);
        }
        try {
            Map<String, Object> result = handler.handle(m, (Map<String, Object>) params);
            Map<String, Object> response = new LinkedHashMap<>();
            response.put("jsonrpc", "2.0");
            response.put("id", id);
            response.put("result", result);
            return response;
        } catch (McpHandler.McpException e) {
            return error(id, e.code, e.getMessage(), e.data);
        } catch (RuntimeException e) {
            log.error("request {} failed", m, e);
            return error(id, INTERNAL_ERROR, "Internal error", null);
        }
    }

    private static Map<String, Object> error(Object id, int code, String message, Object data) {
        Map<String, Object> err = new LinkedHashMap<>();
        err.put("code", code);
        err.put("message", message);
        if (data != null) {
            err.put("data", data);
        }
        Map<String, Object> response = new LinkedHashMap<>();
        response.put("jsonrpc", "2.0");
        response.put("id", id);
        response.put("error", err);
        return response;
    }
}
