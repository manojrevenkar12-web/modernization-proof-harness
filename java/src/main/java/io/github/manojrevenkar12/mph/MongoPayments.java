package io.github.manojrevenkar12.mph;

import com.mongodb.client.ClientSession;
import com.mongodb.client.MongoClient;
import com.mongodb.client.MongoCollection;
import com.mongodb.client.MongoDatabase;
import com.mongodb.client.model.Filters;
import com.mongodb.client.model.FindOneAndUpdateOptions;
import com.mongodb.client.model.ReturnDocument;
import com.mongodb.client.model.Sorts;
import com.mongodb.client.model.Updates;
import org.bson.Document;
import org.bson.conversions.Bson;
import org.bson.types.Decimal128;

import java.math.BigDecimal;
import java.math.RoundingMode;
import java.util.ArrayList;
import java.util.List;

/**
 * The converted procedures on MongoDB. Payments embed their ledger entries and status history; writes of one
 * procedure run in one multi-document transaction, so a failure part-way leaves nothing behind, as the legacy
 * function's transaction does. Amounts are minor units; rates are Decimal128; rounding is half away from zero
 * (PostgreSQL round(numeric)), not Java's or Python's default half to even.
 */
public final class MongoPayments implements PaymentsPort {
    private final MongoClient client;
    private final MongoDatabase db;

    public MongoPayments(MongoClient client, String database) {
        this.client = client;
        this.db = client.getDatabase(database);
    }

    private MongoCollection<Document> c(String name) {
        return db.getCollection(name);
    }

    static long roundHalfAway(BigDecimal x) {
        return x.setScale(0, RoundingMode.HALF_UP).longValueExact();
    }

    @Override
    public long calcFee(long amount, String ccy, String channel) {
        Bson filter = Filters.and(Filters.eq("ccy", ccy), Filters.eq("channel", channel),
                Filters.lte("min_amount", amount),
                Filters.or(Filters.eq("max_amount", null), Filters.gt("max_amount", amount)));
        Document t = c("fee_tiers").find(filter).sort(Sorts.descending("min_amount")).first();
        if (t == null) {
            return 0;
        }
        BigDecimal raw = BigDecimal.valueOf(amount).multiply(BigDecimal.valueOf(t.getInteger("fee_bps")))
                .divide(BigDecimal.valueOf(10000));
        long fee = roundHalfAway(raw);
        return Math.max(number(t, "fee_min"), Math.min(number(t, "fee_max"), fee));
    }

    @Override
    public long convertAmount(long amount, String from, String to, String on) {
        if (from.equals(to)) {
            return amount;
        }
        Document r = c("fx_rates").find(Filters.and(Filters.eq("ccy_from", from), Filters.eq("ccy_to", to),
                Filters.lte("valid_from", on))).sort(Sorts.descending("valid_from")).first();
        if (r == null) {
            throw new NoRateException();
        }
        BigDecimal rate = r.get("rate", Decimal128.class).bigDecimalValue();
        return roundHalfAway(BigDecimal.valueOf(amount).multiply(rate));
    }

    @Override
    public String postPayment(String msgId, String debtor, String creditor, long amount, String ccy,
                              String valueDate, String channel) {
        if (c("payments").find(Filters.eq("_id", msgId)).first() != null) {
            return "DUPLICATE";
        }
        Document d = c("accounts").find(Filters.eq("_id", debtor)).first();
        Document cr = c("accounts").find(Filters.eq("_id", creditor)).first();
        if (d == null || cr == null || !"ACTIVE".equals(d.getString("status"))
                || !"ACTIVE".equals(cr.getString("status"))) {
            return "REJECTED_ACCOUNT";
        }
        if (amount <= 0 || !d.getString("ccy").equals(ccy)) {
            return "REJECTED_INVALID";
        }
        long fee = calcFee(amount, ccy, channel);
        Document base = new Document("_id", msgId).append("debtor", debtor).append("creditor", creditor)
                .append("amount", amount).append("ccy", ccy).append("value_date", valueDate)
                .append("channel", channel).append("fee", fee);
        boolean sanctioned = c("sanctions").find(Filters.eq("_id", Names.normalise(cr.getString("holder_name"))))
                .first() != null;
        if (sanctioned) {
            insertOnly(base.append("status", "HELD").append("reason", "SANCTIONS"), "HELD");
            return "HELD";
        }
        if (number(d, "balance_minor") < amount + fee) {
            insertOnly(base.append("status", "REJECTED").append("reason", "INSUFFICIENT_FUNDS"), "REJECTED");
            return "REJECTED";
        }
        long credit = convertAmount(amount, ccy, cr.getString("ccy"), valueDate);
        long seq = nextSeq("entry", fee > 0 ? 4 : 2);
        List<Document> entries = new ArrayList<>();
        entries.add(entry(seq, debtor, d.getString("ccy"), -amount, "PRINCIPAL", valueDate));
        entries.add(entry(seq + 1, creditor, cr.getString("ccy"), credit, "PRINCIPAL", valueDate));
        if (fee > 0) {
            entries.add(entry(seq + 2, debtor, d.getString("ccy"), -fee, "FEE", valueDate));
            entries.add(entry(seq + 3, "FEES-" + ccy, ccy, fee, "FEE", valueDate));
        }
        Document payment = base.append("status", "POSTED").append("entries", entries)
                .append("history", List.of(new Document("from", null).append("to", "POSTED")
                        .append("seq", nextSeq("history", 1))));
        try (ClientSession s = client.startSession()) {
            s.withTransaction(() -> {
                c("payments").insertOne(s, payment);
                c("accounts").updateOne(s, Filters.eq("_id", debtor), Updates.combine(
                        Updates.inc("balance_minor", -amount - fee), Updates.set("last_activity", valueDate)));
                c("accounts").updateOne(s, Filters.eq("_id", creditor), Updates.combine(
                        Updates.inc("balance_minor", credit), Updates.set("last_activity", valueDate)));
                if (fee > 0) {
                    c("accounts").updateOne(s, Filters.eq("_id", "FEES-" + ccy), Updates.inc("balance_minor", fee));
                }
                return null;
            });
        }
        return "POSTED";
    }

    private void insertOnly(Document payment, String status) {
        payment.append("entries", List.of()).append("history",
                List.of(new Document("from", null).append("to", status).append("seq", nextSeq("history", 1))));
        c("payments").insertOne(payment);
    }

    private long nextSeq(String name, int n) {
        Document doc = c("counters").findOneAndUpdate(Filters.eq("_id", name), Updates.inc("v", n),
                new FindOneAndUpdateOptions().upsert(true).returnDocument(ReturnDocument.AFTER));
        return number(doc, "v") - n + 1;
    }

    private static Document entry(long seq, String account, String ccy, long amount, String type, String day) {
        return new Document("seq", seq).append("account_id", account).append("ccy", ccy).append("amount", amount)
                .append("type", type).append("posted_on", day);
    }

    private static long number(Document d, String key) {
        return ((Number) d.get(key)).longValue();
    }

    @Override
    public long balance(String accountId) {
        return number(c("accounts").find(Filters.eq("_id", accountId)).first(), "balance_minor");
    }

    @Override
    public void setHolderName(String accountId, String name) {
        c("accounts").updateOne(Filters.eq("_id", accountId), Updates.set("holder_name", name));
    }
}
