package io.github.manojrevenkar12.mph;

import org.junit.jupiter.api.Test;

import java.math.BigDecimal;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

/** Runs without any database: the two rules the converted code most often gets wrong. */
class NamesAndRoundingTest {

    @Test
    void normalisesNamesLikeTheLegacyFunction() {
        assertEquals("MARTA GARCIA", Names.normalise("  marta   Garcia "));
        assertEquals("MARTA GARCIA", Names.normalise("MARTA\tGARCIA"));
    }

    @Test
    void roundsHalfAwayFromZeroLikePostgresRoundNumeric() {
        assertEquals(3, MongoPayments.roundHalfAway(new BigDecimal("2.5")));
        assertEquals(-3, MongoPayments.roundHalfAway(new BigDecimal("-2.5")));
        assertEquals(2, MongoPayments.roundHalfAway(new BigDecimal("2.4999999")));
    }

    @Test
    void vectorsWereExportedFromTheLegacySide() {
        assertTrue(Vectors.cases().size() > 200, "expected the exported legacy-verified vectors");
        assertTrue(Vectors.estate().get("accounts").size() > 40);
    }
}
