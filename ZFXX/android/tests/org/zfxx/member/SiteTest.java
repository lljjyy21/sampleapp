package org.zfxx.member;

import java.util.Objects;

public final class SiteTest {
    private static void expect(String expected, String value, boolean root) {
        String actual = Site.origin(value, root, false);
        if (!Objects.equals(expected, actual)) throw new AssertionError(value + " -> " + actual);
    }
    public static void main(String[] args) {
        expect("https://example.org", "HTTPS://EXAMPLE.ORG:443/", true);
        expect("https://example.org:8443", "https://example.org:8443", true);
        expect("https://example.org", "https://example.org/docs?q=a#one", false);
        expect("https://other.example.org", "https://other.example.org/a", false);
        String[] bad = {"http://example.org", "https://x@example.org", "file:///data/a",
                "https://example.org/foo", "https://example.org?next=x", "https://example.org#x",
                "https://example.org:0", "https://example.org:65536", "https://example.org:",
                "https://example.org\\@elsewhere.org", "https://example.org%2felsewhere.org",
                "javascript:alert(1)", "data:text/html,anything", "intent://example.org"};
        for (String raw : bad) expect(null, raw, true);
        if (!"http://10.0.2.2:8586".equals(Site.origin("http://10.0.2.2:8586/", true, true))) throw new AssertionError();
        if (Site.origin("http://10.0.2.2:8586", true, false) != null) throw new AssertionError();
        if (Site.origin("http://example.org", true, true) != null) throw new AssertionError();
        System.out.println("21 site-policy checks passed");
    }
}
