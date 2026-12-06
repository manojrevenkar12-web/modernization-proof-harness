package io.github.manojrevenkar12.mph;

import java.util.Locale;

/** The legacy norm_name(): trim, collapse runs of whitespace, upper-case. */
public final class Names {
    private Names() {
    }

    public static String normalise(String name) {
        return name.trim().replaceAll("\\s+", " ").toUpperCase(Locale.ROOT);
    }
}
