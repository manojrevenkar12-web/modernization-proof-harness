package io.github.manojrevenkar12.mph;

import com.fasterxml.jackson.databind.DeserializationFeature;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;

import java.io.IOException;
import java.io.InputStream;
import java.io.UncheckedIOException;

/** The legacy-verified vectors exported by {@code mph vectors}: the estate, and per case setup, call, output and
 * end balances as the PostgreSQL stored functions produced them. */
final class Vectors {
    static final JsonNode DOC = load();

    private Vectors() {
    }

    private static JsonNode load() {
        ObjectMapper m = new ObjectMapper().enable(DeserializationFeature.USE_BIG_DECIMAL_FOR_FLOATS);
        try (InputStream in = Vectors.class.getResourceAsStream("/vectors.json")) {
            return m.readTree(in);
        } catch (IOException e) {
            throw new UncheckedIOException(e);
        }
    }

    static JsonNode estate() {
        return DOC.get("estate");
    }

    static JsonNode cases() {
        return DOC.get("vectors");
    }

    /** Runs one vector's setup and call on a port; returns the call's output as the legacy side reports it. */
    static Object run(PaymentsPort p, JsonNode v) {
        for (JsonNode s : v.get("setup")) {
            if (s.has("edit")) {
                p.setHolderName(s.get("account").asText(), s.get("value").asText());
            } else {
                call(p, s.get("proc").asText(), s.get("args"));
            }
        }
        return call(p, v.get("proc").asText(), v.get("args"));
    }

    static Object call(PaymentsPort p, String proc, JsonNode a) {
        return switch (proc) {
            case "calc_fee" -> p.calcFee(a.get(0).asLong(), a.get(1).asText(), a.get(2).asText());
            case "convert_amount" -> {
                try {
                    yield p.convertAmount(a.get(0).asLong(), a.get(1).asText(), a.get(2).asText(),
                            a.get(3).asText());
                } catch (PaymentsPort.NoRateException e) {
                    yield "ERROR:NO_RATE";
                }
            }
            case "post_payment" -> p.postPayment(a.get(0).asText(), a.get(1).asText(), a.get(2).asText(),
                    a.get(3).asLong(), a.get(4).asText(), a.get(5).asText(), a.get(6).asText());
            default -> throw new IllegalArgumentException(proc);
        };
    }

    static Object expected(JsonNode v) {
        JsonNode e = v.get("expected");
        return e.isNumber() ? (Object) e.asLong() : e.asText();
    }
}
