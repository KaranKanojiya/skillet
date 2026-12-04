package dev.skillet.server;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.TreeMap;

import tools.jackson.databind.json.JsonMapper;

/** The simulated Kafka cluster from fixtures/kafka-sim.json. Mirrors skillet/kafka_sim.py result for result. */
final class KafkaSimulator {

    static final class ToolException extends RuntimeException {
        ToolException(String message) {
            super(message);
        }
    }

    private final Map<String, Map<String, Object>> groups;
    private final Map<String, List<Object>> messages;

    @SuppressWarnings("unchecked")
    private KafkaSimulator(Map<String, Object> data) {
        this.groups = new TreeMap<>((Map<String, Map<String, Object>>) data.get("groups"));
        this.messages = (Map<String, List<Object>>) data.getOrDefault("messages", Map.of());
    }

    @SuppressWarnings("unchecked")
    static KafkaSimulator fromFile(Path fixture, JsonMapper mapper) throws IOException {
        Path real = fixture.toRealPath();
        return new KafkaSimulator(mapper.readValue(Files.readString(real), Map.class));
    }

    Map<String, Object> listConsumerGroups() {
        List<Object> out = new ArrayList<>();
        groups.forEach((name, g) -> out.add(Map.of("group", name, "topic", g.get("topic"))));
        return Map.of("groups", out);
    }

    @SuppressWarnings("unchecked")
    Map<String, Object> getConsumerLag(String group) {
        Map<String, Object> g = groups.get(group);
        if (g == null) {
            throw new ToolException("Unknown consumer group: " + group);
        }
        List<Map<String, Object>> partitions = (List<Map<String, Object>>) g.get("partitions");
        long total = partitions.stream().mapToLong(p -> ((Number) p.get("lag")).longValue()).sum();
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("group", group);
        out.put("topic", g.get("topic"));
        out.put("consumers", g.get("consumers"));
        out.put("avg_processing_ms", g.get("avg_processing_ms"));
        out.put("produce_rate_per_s", g.get("produce_rate_per_s"));
        out.put("consume_rate_per_s", g.get("consume_rate_per_s"));
        out.put("total_lag", total);
        out.put("partitions", partitions);
        return out;
    }

    Map<String, Object> peekMessages(String topic, int partition, int limit) {
        if (limit < 1 || limit > 20) {
            throw new ToolException("limit must be between 1 and 20");
        }
        List<Object> records = messages.get(topic + "/" + partition);
        if (records == null) {
            throw new ToolException("No messages for " + topic + " partition " + partition);
        }
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("topic", topic);
        out.put("partition", partition);
        out.put("messages", records.subList(0, Math.min(limit, records.size())));
        return out;
    }

    Map<String, Object> resetOffsets(String group, int partition, long toOffset) {
        if (!groups.containsKey(group)) {
            throw new ToolException("Unknown consumer group: " + group);
        }
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("group", group);
        out.put("partition", partition);
        out.put("to_offset", toOffset);
        out.put("status", "simulated: no data was changed");
        return out;
    }
}
