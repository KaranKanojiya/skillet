package dev.skillet.server;

import java.io.IOException;
import java.nio.charset.CharacterCodingException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.LinkOption;
import java.nio.file.Path;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.ArrayList;
import java.util.HexFormat;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.regex.Pattern;
import java.util.stream.Stream;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

/**
 * Directory-backed skill catalog. Every folder containing a SKILL.md becomes a skill with a
 * complete manifest (every file, SHA-256 digest, byte size). Mirrors skillet/catalog.py.
 */
public final class SkillCatalog {

    static final String SKILL_FILE = "SKILL.md";
    static final int MAX_RESOURCES_PER_SKILL = 512;
    static final long MAX_BYTES_PER_SKILL = 16L * 1024 * 1024;
    private static final Pattern NAME = Pattern.compile("^[a-z0-9]+(?:-[a-z0-9]+)*$");
    private static final Logger log = LoggerFactory.getLogger(SkillCatalog.class);

    public record SkillFile(String uri, String digest, long size) {
    }

    public record CatalogFile(String uri, String mimeType, byte[] data) {
    }

    public record SkillEntry(String uri, Map<String, Object> frontmatter, List<SkillFile> resources) {

        String name() {
            return String.valueOf(frontmatter.get("name"));
        }

        String root() {
            return uri.substring(0, uri.length() - SKILL_FILE.length() - 1);
        }

        Map<String, Object> toWire() {
            List<Map<String, Object>> files = new ArrayList<>();
            for (SkillFile f : resources) {
                Map<String, Object> item = new LinkedHashMap<>();
                item.put("uri", f.uri());
                item.put("digest", f.digest());
                item.put("size", f.size());
                files.add(item);
            }
            Map<String, Object> wire = new LinkedHashMap<>();
            wire.put("uri", uri);
            wire.put("frontmatter", frontmatter);
            wire.put("resources", files);
            return wire;
        }
    }

    private final Path root;
    private final List<SkillEntry> entries = new ArrayList<>();
    private final Map<String, CatalogFile> files = new LinkedHashMap<>();
    private final Map<String, String> skipped = new LinkedHashMap<>();

    private SkillCatalog(Path root) {
        this.root = root;
    }

    /** The directory comes from operator configuration; it is resolved here and every served file is confined to it. */
    public static SkillCatalog fromDirectory(Path directory) throws IOException {
        Path root = directory.toRealPath();
        if (!Files.isDirectory(root)) {
            throw new IOException("skills directory is not a directory: " + root);
        }
        SkillCatalog catalog = new SkillCatalog(root);
        catalog.scan();
        return catalog;
    }

    public List<SkillEntry> entries() {
        return entries;
    }

    public Map<String, CatalogFile> files() {
        return files;
    }

    public Map<String, String> skipped() {
        return skipped;
    }

    public Optional<SkillEntry> get(String uri) {
        return entries.stream().filter(e -> e.uri().equals(uri)).findFirst();
    }

    private void scan() throws IOException {
        List<Path> skillFiles;
        try (Stream<Path> walk = Files.walk(root)) {
            skillFiles = walk.filter(p -> p.getFileName().toString().equals(SKILL_FILE))
                    .filter(p -> !isHidden(p) && !Files.isSymbolicLink(p))
                    .map(p -> root.relativize(p).toString())
                    .sorted()
                    .map(root::resolve)
                    .toList();
        }
        for (Path skillMd : skillFiles) {
            Path skillDir = skillMd.getParent();
            if (skillDir.equals(root)) {
                skipped.put(skillMd.toString(), "SKILL.md at the catalog root has no skill directory");
                continue;
            }
            String skillPath = posix(root.relativize(skillDir));
            try {
                build(skillDir, skillPath);
            } catch (IllegalArgumentException | IOException e) {
                skipped.put(skillPath, e.getMessage());
                log.warn("skipping skill {}: {}", skillPath, e.getMessage());
            }
        }
    }

    private void build(Path skillDir, String skillPath) throws IOException {
        Map<String, Object> frontmatter = Frontmatter.parse(decodeUtf8(Files.readAllBytes(skillDir.resolve(SKILL_FILE))));
        Object name = frontmatter.get("name");
        if (!(name instanceof String n) || n.length() > 64 || !NAME.matcher(n).matches()) {
            throw new IllegalArgumentException("bad_name: frontmatter.name must be 1-64 lowercase letters, digits and single hyphens");
        }
        if (!n.equals(skillDir.getFileName().toString())) {
            throw new IllegalArgumentException("name_mismatch: directory " + skillDir.getFileName() + " != frontmatter.name " + n);
        }
        Object description = frontmatter.get("description");
        if (!(description instanceof String d) || d.isBlank() || d.length() > 1024) {
            throw new IllegalArgumentException("bad_description: frontmatter.description must be 1-1024 characters");
        }

        String base = "skill://" + skillPath;
        List<Path> paths;
        try (Stream<Path> walk = Files.walk(skillDir)) {
            paths = walk.filter(p -> !Files.isDirectory(p, LinkOption.NOFOLLOW_LINKS) && !isHidden(p))
                    .map(p -> posix(skillDir.relativize(p)))
                    .sorted()
                    .map(skillDir::resolve)
                    .toList();
        }
        List<CatalogFile> built = new ArrayList<>();
        long total = 0;
        for (Path path : paths) {
            if (Files.isSymbolicLink(path)) {
                throw new IllegalArgumentException("symlink: " + path + " is a symlink; skills must be regular files");
            }
            Path real = path.toRealPath();
            if (!real.startsWith(root)) {
                throw new IllegalArgumentException("path_escape: " + path + " resolves outside the catalog root");
            }
            String relative = posix(skillDir.relativize(path));
            byte[] data = Files.readAllBytes(real);
            total += data.length;
            built.add(new CatalogFile(base + "/" + relative, mimeType(relative), data));
        }
        if (built.size() > MAX_RESOURCES_PER_SKILL) {
            throw new IllegalArgumentException("too_many_resources: " + built.size() + " files exceeds " + MAX_RESOURCES_PER_SKILL);
        }
        if (total > MAX_BYTES_PER_SKILL) {
            throw new IllegalArgumentException("too_large: skill exceeds " + MAX_BYTES_PER_SKILL + " bytes");
        }

        List<SkillFile> manifest = built.stream().map(f -> new SkillFile(f.uri(), sha256(f.data()), f.data().length)).toList();
        entries.add(new SkillEntry(base + "/" + SKILL_FILE, frontmatter, manifest));
        built.forEach(f -> files.putIfAbsent(f.uri(), f));
    }

    static String sha256(byte[] data) {
        try {
            return "sha256:" + HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(data));
        } catch (NoSuchAlgorithmException e) {
            throw new IllegalStateException(e);
        }
    }

    static String decodeUtf8(byte[] data) throws CharacterCodingException {
        return StandardCharsets.UTF_8.newDecoder().decode(java.nio.ByteBuffer.wrap(data)).toString();
    }

    private static String mimeType(String relative) {
        if (relative.endsWith(".md")) {
            return "text/markdown";
        }
        if (relative.endsWith(".sh")) {
            return "application/x-sh";
        }
        if (relative.endsWith(".json")) {
            return "application/json";
        }
        return "text/plain";
    }

    private boolean isHidden(Path path) {
        for (Path part : root.relativize(path)) {
            if (part.toString().startsWith(".")) {
                return true;
            }
        }
        return false;
    }

    private static String posix(Path relative) {
        return relative.toString().replace('\\', '/');
    }
}
