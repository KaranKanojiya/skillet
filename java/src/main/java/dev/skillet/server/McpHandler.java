package dev.skillet.server;

import java.util.ArrayList;
import java.util.Base64;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.function.Function;

import dev.skillet.server.SkillCatalog.CatalogFile;
import dev.skillet.server.SkillCatalog.SkillEntry;

/**
 * Dispatches MCP requests (protocol revision 2026-07-28) to results.
 *
 * <p>2026-07-28 is stateless: there is no initialize handshake. A client calls
 * {@code server/discover} once, then sends every request with the protocol version,
 * client info and client capabilities in {@code params._meta}.
 */
final class McpHandler {

    static final String PROTOCOL_VERSION = "2026-07-28";
    static final String EXTENSION_ID = "io.modelcontextprotocol/skills";
    static final String META_PREFIX = "io.modelcontextprotocol/";
    private static final List<String> ENVELOPE_KEYS = List.of(META_PREFIX + "protocolVersion", META_PREFIX + "clientInfo", META_PREFIX + "clientCapabilities");
    private static final long LIST_TTL_MS = 60_000;

    static final int INVALID_PARAMS = -32602;
    static final int METHOD_NOT_FOUND = -32601;
    static final int UNSUPPORTED_PROTOCOL_VERSION = -32022;

    static final class McpException extends RuntimeException {
        final int code;
        final Object data;

        McpException(int code, String message, Object data) {
            super(message);
            this.code = code;
            this.data = data;
        }
    }

    private record Tool(String name, String description, Map<String, Object> inputSchema, Map<String, Object> annotations,
            Function<Map<String, Object>, Map<String, Object>> run) {
    }

    private final String serverName;
    private final int pageSize;
    private final SkillCatalog catalog;
    private final Map<String, Tool> tools = new LinkedHashMap<>();

    McpHandler(String serverName, int pageSize, SkillCatalog catalog, KafkaSimulator kafka) {
        this.serverName = serverName;
        this.pageSize = pageSize;
        this.catalog = catalog;
        if (kafka != null) {
            registerKafkaTools(kafka);
        }
    }

    Map<String, Object> handle(String method, Map<String, Object> params) {
        checkEnvelope(params);
        Map<String, Object> result = switch (method) {
            case "server/discover" -> discover();
            case "resources/list" -> resourcesList();
            case "resources/read" -> resourcesRead(requireString(params, "uri"));
            case "tools/list" -> toolsList();
            case "tools/call" -> toolsCall(requireString(params, "name"), argumentsOf(params));
            case "skills/list" -> skillsList(params.get("cursor"));
            case "skills/get" -> skillsGet(requireString(params, "uri"));
            default -> throw new McpException(METHOD_NOT_FOUND, "Method not found", method);
        };
        result.put("_meta", Map.of(META_PREFIX + "serverInfo", Map.of("name", serverName, "version", "0.1.0")));
        return result;
    }

    private void checkEnvelope(Map<String, Object> params) {
        Object meta = params.get("_meta");
        if (!(meta instanceof Map<?, ?> m) || !m.keySet().containsAll(ENVELOPE_KEYS)) {
            throw new McpException(INVALID_PARAMS, "params._meta is missing the required envelope key(s)", ENVELOPE_KEYS);
        }
        Object version = m.get(META_PREFIX + "protocolVersion");
        if (!PROTOCOL_VERSION.equals(version)) {
            throw new McpException(UNSUPPORTED_PROTOCOL_VERSION, "Unsupported protocol version",
                    Map.of("supported", List.of(PROTOCOL_VERSION), "requested", String.valueOf(version)));
        }
    }

    private Map<String, Object> discover() {
        Map<String, Object> capabilities = new LinkedHashMap<>();
        capabilities.put("extensions", Map.of(EXTENSION_ID, Map.of()));
        capabilities.put("resources", Map.of());
        if (!tools.isEmpty()) {
            capabilities.put("tools", Map.of());
        }
        Map<String, Object> result = complete(0);
        result.put("capabilities", capabilities);
        result.put("supportedVersions", List.of(PROTOCOL_VERSION));
        result.put("instructions", "Serves Agent Skills over MCP (SEP-2640)." + (tools.isEmpty() ? "" : " Kafka tools run against a simulated cluster."));
        return result;
    }

    private Map<String, Object> resourcesList() {
        List<Map<String, Object>> resources = new ArrayList<>();
        for (CatalogFile f : catalog.files().values()) {
            Map<String, Object> r = new LinkedHashMap<>();
            r.put("uri", f.uri());
            r.put("name", f.uri().substring(f.uri().lastIndexOf('/') + 1));
            r.put("mimeType", f.mimeType());
            resources.add(r);
        }
        Map<String, Object> result = complete(LIST_TTL_MS);
        result.put("resources", resources);
        return result;
    }

    private Map<String, Object> resourcesRead(String uri) {
        CatalogFile f = catalog.files().get(uri);
        if (f == null) {
            throw new McpException(INVALID_PARAMS, "Unknown resource: " + uri, Map.of("uri", uri));
        }
        Map<String, Object> content = new LinkedHashMap<>();
        content.put("uri", uri);
        content.put("mimeType", f.mimeType());
        try {
            content.put("text", SkillCatalog.decodeUtf8(f.data()));
        } catch (java.nio.charset.CharacterCodingException e) {
            content.put("blob", Base64.getEncoder().encodeToString(f.data()));
        }
        Map<String, Object> result = complete(0);
        result.put("contents", List.of(content));
        return result;
    }

    private Map<String, Object> skillsList(Object cursor) {
        List<SkillEntry> entries = catalog.entries();
        int start = 0;
        if (cursor != null) {
            if (!(cursor instanceof String s) || !s.matches("\\d{1,9}") || Integer.parseInt(s) > entries.size()) {
                throw new McpException(INVALID_PARAMS, "invalid cursor: " + cursor, null);
            }
            start = Integer.parseInt(s);
        }
        int end = Math.min(start + pageSize, entries.size());
        Map<String, Object> result = complete(LIST_TTL_MS);
        result.put("skills", entries.subList(start, end).stream().map(SkillEntry::toWire).toList());
        if (end < entries.size()) {
            result.put("nextCursor", String.valueOf(end));
        }
        return result;
    }

    private Map<String, Object> skillsGet(String uri) {
        SkillEntry entry = uri.endsWith("/" + SkillCatalog.SKILL_FILE) ? catalog.get(uri).orElse(null) : null;
        if (entry == null) {
            throw new McpException(INVALID_PARAMS, "Unknown skill: " + uri, Map.of("uri", uri));
        }
        Map<String, Object> result = complete(LIST_TTL_MS);
        result.put("skill", entry.toWire());
        return result;
    }

    private Map<String, Object> toolsList() {
        List<Map<String, Object>> list = new ArrayList<>();
        for (Tool t : tools.values()) {
            Map<String, Object> item = new LinkedHashMap<>();
            item.put("name", t.name());
            item.put("description", t.description());
            item.put("inputSchema", t.inputSchema());
            item.put("annotations", t.annotations());
            list.add(item);
        }
        Map<String, Object> result = complete(0);
        result.put("tools", list);
        return result;
    }

    private Map<String, Object> toolsCall(String name, Map<String, Object> arguments) {
        Tool tool = tools.get(name);
        if (tool == null) {
            return toolResult("Unknown tool: " + name, true);
        }
        try {
            return toolResult(Json.dumpSorted(tool.run().apply(arguments)), false);
        } catch (KafkaSimulator.ToolException | IllegalArgumentException e) {
            // Same wording as the official Python SDK, so clients see one error format from either server.
            return toolResult("Error executing tool " + name + ": " + e.getMessage(), true);
        }
    }

    private static Map<String, Object> toolResult(String text, boolean isError) {
        Map<String, Object> result = new LinkedHashMap<>();
        result.put("content", List.of(Map.of("type", "text", "text", text)));
        result.put("isError", isError);
        result.put("resultType", "complete");
        return result;
    }

    private void registerKafkaTools(KafkaSimulator kafka) {
        Map<String, Object> readOnly = Map.of("readOnlyHint", true);
        tools.put("list_consumer_groups", new Tool("list_consumer_groups", "List consumer groups and the topic each one reads.",
                schema(Map.of(), List.of()), readOnly, args -> kafka.listConsumerGroups()));
        tools.put("get_consumer_lag", new Tool("get_consumer_lag", "Per-partition lag, trend, consumer count and rates for one consumer group.",
                schema(Map.of("group", Map.of("type", "string")), List.of("group")), readOnly,
                args -> kafka.getConsumerLag(stringArg(args, "group"))));
        tools.put("peek_messages", new Tool("peek_messages", "Read the records at the head of a partition without consuming them.",
                schema(Map.of("topic", Map.of("type", "string"), "partition", Map.of("type", "integer"), "limit", Map.of("type", "integer", "default", 3)),
                        List.of("topic", "partition")),
                readOnly, args -> kafka.peekMessages(stringArg(args, "topic"), intArg(args, "partition", null), intArg(args, "limit", 3))));
        tools.put("reset_offsets", new Tool("reset_offsets", "Move a consumer group's committed offset. Skipped messages are lost.",
                schema(Map.of("group", Map.of("type", "string"), "partition", Map.of("type", "integer"), "to_offset", Map.of("type", "integer")),
                        List.of("group", "partition", "to_offset")),
                Map.of("destructiveHint", true),
                args -> kafka.resetOffsets(stringArg(args, "group"), intArg(args, "partition", null), intArg(args, "to_offset", null))));
    }

    private static Map<String, Object> schema(Map<String, Object> properties, List<String> required) {
        Map<String, Object> s = new LinkedHashMap<>();
        s.put("type", "object");
        s.put("properties", properties);
        s.put("required", required);
        return s;
    }

    private static Map<String, Object> complete(long ttlMs) {
        Map<String, Object> result = new LinkedHashMap<>();
        result.put("resultType", "complete");
        result.put("ttlMs", ttlMs);
        result.put("cacheScope", "private");
        return result;
    }

    private static String requireString(Map<String, Object> params, String key) {
        if (params.get(key) instanceof String s) {
            return s;
        }
        throw new McpException(INVALID_PARAMS, "params." + key + " must be a string", null);
    }

    @SuppressWarnings("unchecked")
    private static Map<String, Object> argumentsOf(Map<String, Object> params) {
        Object args = params.get("arguments");
        return args instanceof Map<?, ?> m ? (Map<String, Object>) m : Map.of();
    }

    private static String stringArg(Map<String, Object> args, String key) {
        if (args.get(key) instanceof String s) {
            return s;
        }
        throw new IllegalArgumentException("argument '" + key + "' must be a string");
    }

    private static int intArg(Map<String, Object> args, String key, Integer fallback) {
        Object v = args.get(key);
        if (v == null && fallback != null) {
            return fallback;
        }
        if (v instanceof Integer || v instanceof Long) {
            return ((Number) v).intValue();
        }
        throw new IllegalArgumentException("argument '" + key + "' must be an integer");
    }
}
