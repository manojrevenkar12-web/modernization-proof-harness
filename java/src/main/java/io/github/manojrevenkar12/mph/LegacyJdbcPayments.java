package io.github.manojrevenkar12.mph;

import java.sql.Connection;
import java.sql.Date;
import java.sql.PreparedStatement;
import java.sql.ResultSet;
import java.sql.SQLException;
import java.sql.Savepoint;

/** The legacy side: the stored functions called over JDBC, the way the old application layer calls them. */
public final class LegacyJdbcPayments implements PaymentsPort {
    private final Connection conn;

    public LegacyJdbcPayments(Connection conn) {
        this.conn = conn;
    }

    @Override
    public long calcFee(long amount, String ccy, String channel) {
        return scalarLong("select calc_fee(?::bigint, ?::char(3), ?)", amount, ccy, channel);
    }

    @Override
    public long convertAmount(long amount, String from, String to, String on) {
        try {
            return scalarLong("select convert_amount(?::bigint, ?::char(3), ?::char(3), ?::date)", amount, from, to,
                    Date.valueOf(on));
        } catch (IllegalStateException e) {
            if (e.getCause() instanceof SQLException s && s.getMessage().contains("NO_RATE")) {
                throw new NoRateException();
            }
            throw e;
        }
    }

    @Override
    public String postPayment(String msgId, String debtor, String creditor, long amount, String ccy,
                              String valueDate, String channel) {
        return scalarString("select post_payment(?, ?, ?, ?::bigint, ?::char(3), ?::date, ?)", msgId, debtor,
                creditor, amount, ccy, Date.valueOf(valueDate), channel);
    }

    @Override
    public long balance(String accountId) {
        return scalarLong("select balance_minor from accounts where account_id = ?", accountId);
    }

    @Override
    public void setHolderName(String accountId, String name) {
        try (PreparedStatement ps = conn.prepareStatement("update accounts set holder_name = ? where account_id = ?")) {
            ps.setString(1, name);
            ps.setString(2, accountId);
            ps.executeUpdate();
        } catch (SQLException e) {
            throw new IllegalStateException(e);
        }
    }

    private long scalarLong(String sql, Object... args) {
        return ((Number) scalar(sql, args)).longValue();
    }

    private String scalarString(String sql, Object... args) {
        return (String) scalar(sql, args);
    }

    /** One call; inside a transaction it runs under a savepoint, so a raised error (NO_RATE) leaves the
     * transaction usable, as the legacy application layer does. */
    private Object scalar(String sql, Object... args) {
        Savepoint sp = null;
        try {
            if (!conn.getAutoCommit()) {
                sp = conn.setSavepoint();
            }
            try (PreparedStatement ps = conn.prepareStatement(sql)) {
                for (int i = 0; i < args.length; i++) {
                    ps.setObject(i + 1, args[i]);
                }
                try (ResultSet rs = ps.executeQuery()) {
                    rs.next();
                    Object out = rs.getObject(1);
                    if (sp != null) {
                        conn.releaseSavepoint(sp);
                    }
                    return out;
                }
            }
        } catch (SQLException e) {
            if (sp != null) {
                try {
                    conn.rollback(sp);
                } catch (SQLException ignored) {
                    // the original error is the one worth reporting
                }
            }
            throw new IllegalStateException(e);
        }
    }
}
