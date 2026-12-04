package dev.skillet.server;

import java.io.IOException;
import java.nio.file.Path;

import org.springframework.boot.CommandLineRunner;
import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;
import org.springframework.boot.context.properties.EnableConfigurationProperties;
import org.springframework.context.annotation.Bean;

import tools.jackson.databind.json.JsonMapper;

/**
 * Skillet MCP server in Spring Boot: serves a folder of Agent Skills (SEP-2640) and a
 * simulated Kafka toolset over stdio, speaking MCP protocol revision 2026-07-28.
 *
 * <p>The official MCP Java SDK (2.2.0) has no seam yet for extension methods such as
 * {@code skills/list} (tracked in modelcontextprotocol/java-sdk#1141), so this server
 * implements the stateless 2026-07-28 wire protocol directly. The conformance suite runs
 * the official Python client against it and the Python server and requires identical results.
 */
@SpringBootApplication
@EnableConfigurationProperties(SkilletProperties.class)
public class SkilletServerApplication {

    public static void main(String[] args) {
        SpringApplication.run(SkilletServerApplication.class, args);
    }

    @Bean
    JsonMapper jsonMapper() {
        return JsonMapper.builder().build();
    }

    @Bean
    SkillCatalog skillCatalog(SkilletProperties properties) throws IOException {
        if (properties.skillsDir() == null || properties.skillsDir().isBlank()) {
            throw new IllegalStateException("set --skillet.skills-dir=<folder of skills>");
        }
        return SkillCatalog.fromDirectory(Path.of(properties.skillsDir()));
    }

    @Bean
    McpHandler mcpHandler(SkilletProperties properties, SkillCatalog catalog, JsonMapper mapper) throws IOException {
        String fixture = properties.kafkaFixture();
        KafkaSimulator kafka = fixture == null || fixture.isBlank() ? null : KafkaSimulator.fromFile(Path.of(fixture), mapper);
        return new McpHandler(properties.name(), properties.pageSize(), catalog, kafka);
    }

    @Bean
    CommandLineRunner stdio(McpHandler handler, JsonMapper mapper) {
        return args -> new StdioServer(handler, mapper).serve(System.in, System.out);
    }
}
