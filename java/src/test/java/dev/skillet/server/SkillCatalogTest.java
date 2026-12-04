package dev.skillet.server;

import static org.assertj.core.api.Assertions.assertThat;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;
import java.util.Map;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

class SkillCatalogTest {

    static final Path SKILLS = Path.of("..", "skills");

    @Test
    void sampleCatalogHasCompleteManifests() throws IOException {
        SkillCatalog catalog = SkillCatalog.fromDirectory(SKILLS);
        assertThat(catalog.entries()).extracting(SkillCatalog.SkillEntry::name).containsExactly("incident-summary", "kafka-lag-triage");

        SkillCatalog.SkillEntry triage = catalog.get("skill://kafka-lag-triage/SKILL.md").orElseThrow();
        assertThat(triage.resources()).extracting(SkillCatalog.SkillFile::uri).containsExactly(
                "skill://kafka-lag-triage/SKILL.md",
                "skill://kafka-lag-triage/references/thresholds.md",
                "skill://kafka-lag-triage/scripts/lag-report.sh");
        byte[] skillMd = Files.readAllBytes(SKILLS.resolve("kafka-lag-triage/SKILL.md"));
        assertThat(triage.resources().get(0).digest()).isEqualTo(SkillCatalog.sha256(skillMd));
        assertThat(triage.resources().get(0).size()).isEqualTo(skillMd.length);
        assertThat(triage.frontmatter().get("metadata")).isEqualTo(Map.of("owner", "platform-streaming", "version", "1.2.0"));
    }

    @Test
    void hiddenFilesAreNeverServed(@TempDir Path tmp) throws IOException {
        Path dir = writeSkill(tmp, "tidy", "tidy");
        Files.write(dir.resolve(".DS_Store"), new byte[] {0, 1});
        SkillCatalog catalog = SkillCatalog.fromDirectory(tmp);
        assertThat(catalog.entries().get(0).resources()).hasSize(1);
    }

    @Test
    void folderMustMatchFrontmatterName(@TempDir Path tmp) throws IOException {
        writeSkill(tmp, "folder-a", "name-b");
        SkillCatalog catalog = SkillCatalog.fromDirectory(tmp);
        assertThat(catalog.entries()).isEmpty();
        assertThat(catalog.skipped().get("folder-a")).startsWith("name_mismatch");
    }

    @Test
    void symlinksAreRefused(@TempDir Path tmp) throws IOException {
        Path outside = Files.writeString(tmp.resolve("outside.txt"), "private");
        Path dir = writeSkill(tmp.resolve("cat"), "linky", "linky");
        Files.createSymbolicLink(dir.resolve("notes.md"), outside);
        SkillCatalog catalog = SkillCatalog.fromDirectory(tmp.resolve("cat"));
        assertThat(catalog.entries()).isEmpty();
        assertThat(catalog.skipped().get("linky")).startsWith("symlink");
    }

    static Path writeSkill(Path root, String folder, String name) throws IOException {
        Path dir = Files.createDirectories(root.resolve(folder));
        Files.writeString(dir.resolve("SKILL.md"), "---\nname: " + name + "\ndescription: Test skill\n---\nBody\n");
        return dir;
    }

    static List<String> uris(SkillCatalog.SkillEntry e) {
        return e.resources().stream().map(SkillCatalog.SkillFile::uri).toList();
    }
}
