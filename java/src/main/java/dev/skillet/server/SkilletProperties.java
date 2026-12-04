package dev.skillet.server;

import org.springframework.boot.context.properties.ConfigurationProperties;
import org.springframework.boot.context.properties.bind.DefaultValue;

@ConfigurationProperties("skillet")
public record SkilletProperties(
        String skillsDir,
        String kafkaFixture,
        @DefaultValue("skillet-java") String name,
        @DefaultValue("50") int pageSize) {
}
