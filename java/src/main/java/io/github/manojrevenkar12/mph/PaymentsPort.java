package io.github.manojrevenkar12.mph;

/**
 * The procedures the estate exposes, whatever stores them. The legacy implementation calls the PostgreSQL stored
 * functions over JDBC; the modern one runs on MongoDB. A dual run calls both with the same inputs.
 */
public interface PaymentsPort {

    long calcFee(long amount, String ccy, String channel);

    /** Throws {@link NoRateException} when no rate is in force, as the legacy function raises NO_RATE. */
    long convertAmount(long amount, String from, String to, String on);

    String postPayment(String msgId, String debtor, String creditor, long amount, String ccy, String valueDate,
                       String channel);

    /** Current balance of an account in minor units. */
    long balance(String accountId);

    /** Fixture edit used by characterisation cases: how a holder's name is typed in the account master. */
    void setHolderName(String accountId, String name);

    final class NoRateException extends RuntimeException {
        public NoRateException() {
            super("NO_RATE");
        }
    }
}
