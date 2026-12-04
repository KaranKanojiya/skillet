package dev.skillet.server;

import static org.assertj.core.api.Assertions.assertThat;

import java.io.IOException;
import java.nio.file.Path;
import java.util.List;
import java.util.Map;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;

import tools.jackson.databind.json.JsonMapper;

@SuppressWarnings("unchecked")
class StdioServerTest {

    static final String META = "\"_meta\":{\"io.modelcontextprotocol/protocolVersion\":\"2026-07-28\","
            + "\"io.modelcontextprotocol/clientInfo\":{\"name\":\"t\",\"version\":\"1\"},"
            + "\"io.modelcontextprotocol/clientCapabilities\":{}}";

    final JsonMapper mapper = JsonMapper.builder().build();
    StdioServer server;

    @BeforeEach
    void setUp() throws IOException {
        SkillCatalog catalog = SkillCatalog.fromDirectory(Path.of("..", "skills"));
        KafkaSimulator kafka = KafkaSimulator.fromFile(Path.of("..", "fixtures", "kafka-sim.json"), mapper);
        server = new StdioServer(new McpHandler("skillet-java", 1, catalog, kafka), mapper);
    }

    Map<String, Object> call(String method, String params) {
        String body = params.isEmpty() ? META : params + "," + META;
        return server.respond("{\"jsonrpc\":\"2.0\",\"id\":7,\"method\":\"" + method + "\",\"params\":{" + body + "}}");
    }

    @Test
    void discoverAdvertisesSkillsExtensionAndResources() {
        Map<String, Object> result = (Map<String, Object>) call("server/discover", "").get("result");
        Map<String, Object> caps = (Map<String, Object>) result.get("capabilities");
        assertThat((Map<String, Object>) caps.get("extensions")).containsKey("io.modelcontextprotocol/skills");
        assertThat(caps).containsKey("resources");
        assertThat(result.get("supportedVersions")).isEqualTo(List.of("2026-07-28"));
    }

    @Test
    void skillsListPaginatesWithCursor() {
        Map<String, Object> page1 = (Map<String, Object>) call("skills/list", "").get("result");
        assertThat((List<Object>) page1.get("skills")).hasSize(1);
        assertThat(page1.get("nextCursor")).isEqualTo("1");
        Map<String, Object> page2 = (Map<String, Object>) call("skills/list", "\"cursor\":\"1\"").get("result");
        assertThat(page2).doesNotContainKey("nextCursor");
        assertThat(page2.get("cacheScope")).isEqualTo("private");
    }

    @Test
    void unknownSkillAndNonSkillUrisAreInvalidParams() {
        for (String uri : List.of("skill://nope/SKILL.md", "skill://kafka-lag-triage/references/thresholds.md")) {
            Map<String, Object> error = (Map<String, Object>) call("skills/get", "\"uri\":\"" + uri + "\"").get("error");
            assertThat(error.get("code")).isEqualTo(-32602);
        }
    }

    @Test
    void unsupportedVersionAndUnknownMethod() {
        Map<String, Object> bad = server.respond("{\"jsonrpc\":\"2.0\",\"id\":1,\"method\":\"tools/list\",\"params\":{\"_meta\":{"
                + "\"io.modelcontextprotocol/protocolVersion\":\"1999-01-01\",\"io.modelcontextprotocol/clientInfo\":{},"
                + "\"io.modelcontextprotocol/clientCapabilities\":{}}}}");
        assertThat(((Map<String, Object>) bad.get("error")).get("code")).isEqualTo(-32022);
        assertThat(((Map<String, Object>) call("bogus/method", "").get("error")).get("code")).isEqualTo(-32601);
        assertThat(server.respond("not json").get("error")).isEqualTo(Map.of("code", -32700, "message", "Parse error"));
        assertThat(server.respond("{\"jsonrpc\":\"2.0\",\"method\":\"notifications/x\"}")).isNull();
    }

    @Test
    void toolCallsReturnSortedJsonOrToolErrors() throws Exception {
        Map<String, Object> ok = (Map<String, Object>) call("tools/call", "\"name\":\"get_consumer_lag\",\"arguments\":{\"group\":\"orders-service\"}").get("result");
        String text = (String) ((List<Map<String, Object>>) ok.get("content")).get(0).get("text");
        assertThat(text).startsWith("{\"avg_processing_ms\":12,").contains("\"total_lag\":48231");
        assertThat(ok.get("isError")).isEqualTo(false);

        Map<String, Object> err = (Map<String, Object>) call("tools/call", "\"name\":\"get_consumer_lag\",\"arguments\":{\"group\":\"nope\"}").get("result");
        assertThat(err.get("isError")).isEqualTo(true);
        assertThat(((List<Map<String, Object>>) err.get("content")).get(0).get("text")).isEqualTo("Error executing tool get_consumer_lag: Unknown consumer group: nope");
    }
}
