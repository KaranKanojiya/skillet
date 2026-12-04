package dev.skillet.server;

import java.time.temporal.TemporalAccessor;
import java.util.ArrayList;
import java.util.Date;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

import org.yaml.snakeyaml.LoaderOptions;
import org.yaml.snakeyaml.Yaml;
import org.yaml.snakeyaml.constructor.SafeConstructor;

/** Parses the YAML frontmatter at the top of a SKILL.md with SnakeYAML's safe constructor. */
final class Frontmatter {

    private Frontmatter() {
    }

    static Map<String, Object> parse(String text) {
        String[] lines = text.split("\r?\n", -1);
        if (lines.length == 0 || !lines[0].equals("---")) {
            throw new IllegalArgumentException("SKILL.md must begin with a '---' frontmatter line");
        }
        StringBuilder header = new StringBuilder();
        for (int i = 1; i < lines.length; i++) {
            if (lines[i].equals("---")) {
                Object parsed = new Yaml(new SafeConstructor(new LoaderOptions())).load(header.toString());
                if (!(parsed instanceof Map<?, ?> map)) {
                    throw new IllegalArgumentException("frontmatter must be a YAML mapping");
                }
                @SuppressWarnings("unchecked")
                Map<String, Object> json = (Map<String, Object>) jsonable(map);
                return json;
            }
            header.append(lines[i]).append('\n');
        }
        throw new IllegalArgumentException("frontmatter has no closing '---' line");
    }

    /** Render YAML values the way they travel as JSON (dates become ISO strings). */
    private static Object jsonable(Object value) {
        if (value instanceof Map<?, ?> map) {
            Map<String, Object> out = new LinkedHashMap<>();
            map.forEach((k, v) -> out.put(String.valueOf(k), jsonable(v)));
            return out;
        }
        if (value instanceof List<?> list) {
            List<Object> out = new ArrayList<>();
            list.forEach(v -> out.add(jsonable(v)));
            return out;
        }
        if (value instanceof Date date) {
            return date.toInstant().toString();
        }
        if (value instanceof TemporalAccessor temporal) {
            return temporal.toString();
        }
        return value;
    }
}
