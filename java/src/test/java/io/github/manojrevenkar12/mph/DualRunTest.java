package io.github.manojrevenkar12.mph;

import com.fasterxml.jackson.databind.JsonNode;
import com.mongodb.client.MongoClient;
import com.mongodb.client.MongoClients;
import com.mongodb.client.MongoDatabase;
import org.bson.Document;
import org.bson.types.Decimal128;
import org.junit.jupiter.api.AfterAll;
import org.junit.jupiter.api.Assumptions;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.DynamicTest;
import org.junit.jupiter.api.TestFactory;

import java.nio.file.Files;
import java.nio.file.Path;
import java.sql.Connection;
import java.sql.DriverManager;
import java.sql.PreparedStatement;
import java.sql.Statement;
import java.util.ArrayList;
import java.util.Iterator;
import java.util.List;
import java.util.Map;
import java.util.stream.Stream;

import static org.junit.jupiter.api.Assertions.assertEquals;

/**
 * The dual run: every exported vector is replayed on the Java/MongoDB implementation and must give the legacy
 * output and the legacy end balances. With MPH_PG_JDBC set, the same vector also runs through JDBC against the
 * stored functions, so the expected values are re-derived live rather than trusted from the file.
 * Needs MPH_MONGO_URI pointing at a replica set (transactions); skipped otherwise.
 */
class DualRunTest {
    private static MongoClient client;
    private static Connection pg;

    @BeforeAll
    static void connect() throws Exception {
        String uri = System.getenv("MPH_MONGO_URI");
        Assumptions.assumeTrue(uri != null && !uri.isBlank(), "MPH_MONGO_URI not set");
        client = MongoClients.create(uri);
        String jdbc = System.getenv("MPH_PG_JDBC");
        if (jdbc != null && !jdbc.isBlank()) {
            pg = DriverManager.getConnection(jdbc);
            loadLegacy(pg);
        }
    }

    @AfterAll
    static void close() throws Exception {
        if (client != null) {
            client.close();
        }
        if (pg != null) {
            pg.close();
        }
    }

    @TestFactory
    Stream<DynamicTest> everyVectorMatchesTheLegacyProcedures() {
        List<DynamicTest> tests = new ArrayList<>();
        for (JsonNode v : Vectors.cases()) {
            tests.add(DynamicTest.dynamicTest(v.get("id").asText(), () -> check(v)));
        }
        return tests.stream();
    }

    private static void check(JsonNode v) throws Exception {
        Object want = Vectors.expected(v);
        MongoDatabase db = freshMongo();
        MongoPayments modern = new MongoPayments(client, db.getName());
        assertEquals(want, Vectors.run(modern, v), "modern output");
        for (Iterator<Map.Entry<String, JsonNode>> it = v.get("balances").fields(); it.hasNext(); ) {
            Map.Entry<String, JsonNode> b = it.next();
            assertEquals(b.getValue().asLong(), modern.balance(b.getKey()), "modern balance " + b.getKey());
        }
        if (pg != null) {
            pg.setAutoCommit(false);
            try {
                LegacyJdbcPayments legacy = new LegacyJdbcPayments(pg);
                assertEquals(want, Vectors.run(legacy, v), "legacy output over JDBC");
                for (Iterator<Map.Entry<String, JsonNode>> it = v.get("balances").fields(); it.hasNext(); ) {
                    Map.Entry<String, JsonNode> b = it.next();
                    assertEquals(b.getValue().asLong(), legacy.balance(b.getKey()), "legacy balance " + b.getKey());
                }
            } finally {
                pg.rollback();
                pg.setAutoCommit(true);
            }
        }
    }

    private static MongoDatabase freshMongo() {
        MongoDatabase db = client.getDatabase("mph_java_dual");
        db.drop();
        JsonNode e = Vectors.estate();
        List<Document> accounts = new ArrayList<>();
        for (JsonNode a : e.get("accounts")) {
            Document d = new Document("_id", a.get("account_id").asText())
                    .append("holder_name", a.get("holder_name").asText()).append("ccy", a.get("ccy").asText())
                    .append("balance_minor", a.get("balance_minor").asLong())
                    .append("status", a.get("status").asText()).append("opened_on", a.get("opened_on").asText());
            if (!a.get("last_activity").isNull()) {
                d.append("last_activity", a.get("last_activity").asText());
            }
            accounts.add(d);
        }
        db.getCollection("accounts").insertMany(accounts);
        List<Document> rates = new ArrayList<>();
        for (JsonNode r : e.get("fx_rates")) {
            rates.add(new Document("ccy_from", r.get("ccy_from").asText()).append("ccy_to", r.get("ccy_to").asText())
                    .append("valid_from", r.get("valid_from").asText())
                    .append("rate", new Decimal128(r.get("rate").decimalValue())));
        }
        db.getCollection("fx_rates").insertMany(rates);
        List<Document> tiers = new ArrayList<>();
        for (JsonNode t : e.get("fee_tiers")) {
            tiers.add(new Document("ccy", t.get("ccy").asText()).append("channel", t.get("channel").asText())
                    .append("min_amount", t.get("min_amount").asLong())
                    .append("max_amount", t.get("max_amount").isNull() ? null : t.get("max_amount").asLong())
                    .append("fee_bps", t.get("fee_bps").asInt()).append("fee_min", t.get("fee_min").asLong())
                    .append("fee_max", t.get("fee_max").asLong()));
        }
        db.getCollection("fee_tiers").insertMany(tiers);
        List<Document> sanctions = new ArrayList<>();
        for (JsonNode s : e.get("sanctions")) {
            sanctions.add(new Document("_id", s.asText()));
        }
        db.getCollection("sanctions").insertMany(sanctions);
        db.createCollection("payments");
        return db;
    }

    private static void loadLegacy(Connection c) throws Exception {
        Path sql = Path.of(System.getProperty("mph.legacySql", "../legacy/sql"));
        try (Statement st = c.createStatement()) {
            st.execute("drop schema public cascade; create schema public");
            st.execute(Files.readString(sql.resolve("01_schema.sql")));
            st.execute(Files.readString(sql.resolve("02_procedures.sql")));
        }
        JsonNode e = Vectors.estate();
        try (PreparedStatement ps = c.prepareStatement("insert into accounts values (?, ?, ?, ?, ?, ?::date, ?::date)")) {
            for (JsonNode a : e.get("accounts")) {
                ps.setString(1, a.get("account_id").asText());
                ps.setString(2, a.get("holder_name").asText());
                ps.setString(3, a.get("ccy").asText());
                ps.setLong(4, a.get("balance_minor").asLong());
                ps.setString(5, a.get("status").asText());
                ps.setString(6, a.get("opened_on").asText());
                ps.setString(7, a.get("last_activity").isNull() ? null : a.get("last_activity").asText());
                ps.addBatch();
            }
            ps.executeBatch();
        }
        try (PreparedStatement ps = c.prepareStatement("insert into fx_rates values (?, ?, ?::date, ?)")) {
            for (JsonNode r : e.get("fx_rates")) {
                ps.setString(1, r.get("ccy_from").asText());
                ps.setString(2, r.get("ccy_to").asText());
                ps.setString(3, r.get("valid_from").asText());
                ps.setBigDecimal(4, r.get("rate").decimalValue());
                ps.addBatch();
            }
            ps.executeBatch();
        }
        try (PreparedStatement ps = c.prepareStatement("insert into fee_tiers values (?, ?, ?, ?, ?, ?, ?)")) {
            for (JsonNode t : e.get("fee_tiers")) {
                ps.setString(1, t.get("ccy").asText());
                ps.setString(2, t.get("channel").asText());
                ps.setLong(3, t.get("min_amount").asLong());
                ps.setObject(4, t.get("max_amount").isNull() ? null : t.get("max_amount").asLong(),
                        java.sql.Types.BIGINT);
                ps.setInt(5, t.get("fee_bps").asInt());
                ps.setLong(6, t.get("fee_min").asLong());
                ps.setLong(7, t.get("fee_max").asLong());
                ps.addBatch();
            }
            ps.executeBatch();
        }
        try (PreparedStatement ps = c.prepareStatement("insert into sanctions values (?)")) {
            for (JsonNode s : e.get("sanctions")) {
                ps.setString(1, s.asText());
                ps.addBatch();
            }
            ps.executeBatch();
        }
    }
}
