import com.google.gson.GsonBuilder;
import java.sql.*;
import java.util.*;

/** Read-only metadata and sample queries. Credentials never enter argv or output. */
public final class ImportCatalog {
    static String env(String key) { return System.getenv(key); }
    static void emit(Object value) {
        new java.io.PrintStream(System.out,true,java.nio.charset.StandardCharsets.UTF_8).println(new GsonBuilder().serializeNulls().create().toJson(value));
    }
    static void fail(String code) { emit(Map.of("error",code)); }
    static void inspect(Connection c) throws Exception {
        String product = env("WB_PRODUCT"), schema = env("WB_SCHEMA"), table = env("WB_TABLE");
        boolean mysql = product.equals("mysql");
        c.setReadOnly(true);
        DatabaseMetaData md = c.getMetaData();
        try (Statement s = c.createStatement()) {
            s.setQueryTimeout(12);
            s.execute("SELECT 1");
            if (env("WB_ACTION").equals("test")) {
                try (ResultSet r = md.getTables(c.getCatalog(), null, "%", new String[]{"TABLE"})) {
                    r.next();
                }
                emit(Map.of("ok",true));
                return;
            }
            if (table.isEmpty()) {
                List<Object> tables = new ArrayList<>();
                try (ResultSet r = md.getTables(c.getCatalog(), null, "%", new String[]{"TABLE"})) {
                    while (r.next() && tables.size()<5000) {
                        String owner = mysql ? c.getCatalog() : r.getString("TABLE_SCHEM");
                        if (owner == null || owner.equals("pg_catalog") || owner.equals("information_schema")) continue;
                        tables.add(Map.of("schema",owner, "table",r.getString("TABLE_NAME")));
                    }
                }
                emit(Map.of("tables",tables));
                return;
            }
            String cat = c.getCatalog();
            if (mysql && !schema.equals(cat)) { fail("schema"); return; }
            boolean found = false;
            try (ResultSet r=md.getTables(cat,mysql?null:schema,table,new String[]{"TABLE"})) {
                while (r.next()) if (table.equals(r.getString("TABLE_NAME")) &&
                    (mysql || schema.equals(r.getString("TABLE_SCHEM")))) found=true;
            }
            if (!found) { fail("schema"); return; }
            TreeMap<Integer,String> keys = new TreeMap<>();
            try (ResultSet r=md.getPrimaryKeys(cat,mysql?null:schema,table)) {
                while (r.next()) keys.put(r.getInt("KEY_SEQ"),r.getString("COLUMN_NAME"));
            }
            List<String> columns = new ArrayList<>();
            try (ResultSet r=md.getColumns(cat,mysql?null:schema,table,"%")) {
                while (r.next()) if (table.equals(r.getString("TABLE_NAME")) &&
                    (mysql || schema.equals(r.getString("TABLE_SCHEM")))) columns.add(r.getString("COLUMN_NAME"));
            }
            Map<String,Object> result=new LinkedHashMap<>();
            result.put("columns",columns);
            result.put("keys",keys.values());
            String query=env("WB_QUERY"); // Generated only by the server from checked identifiers.
            if (!query.isEmpty()) {
                List<Object> rows=new ArrayList<>();
                s.setMaxRows(20);
                try (ResultSet r=s.executeQuery(query+" LIMIT 20")) {
                    ResultSetMetaData m=r.getMetaData();
                    while (r.next()) {
                        Map<String,Object> row=new LinkedHashMap<>();
                        for(int i=1;i<=m.getColumnCount();i++) {
                            String v=r.getString(i);
                            if(v!=null && v.length()>256) v=v.substring(0,256)+"…";
                            row.put(m.getColumnLabel(i),v);
                        }
                        rows.add(row);
                    }
                }
                result.put("rows",rows);
                if (env("WB_COUNT").equals("1")) {
                    try (ResultSet r=s.executeQuery("SELECT COUNT(*) FROM ("+query+") AS wb_sample")) {
                        r.next(); result.put("records",r.getLong(1));
                    }
                }
            }
            emit(result);
        }
    }
    public static void main(String[] args) {
        DriverManager.setLoginTimeout(6);
        try (Connection c=DriverManager.getConnection(env("WB_URL"),env("RIOT_JDBC_USER"),env("RIOT_JDBC_PASS"))) {
            inspect(c);
        } catch(Exception e) {
            String code="connect";
            if (e instanceof SQLException sql) {
                String state=String.valueOf(sql.getSQLState());
                if (state.startsWith("28")) code="auth";
                if (state.startsWith("42")) code="permission";
                if (state.startsWith("57") || sql instanceof SQLTimeoutException) code="timeout";
            }
            for(Throwable t=e;t!=null;t=t.getCause()) if (t instanceof javax.net.ssl.SSLException) code="tls";
            fail(code);
        }
    }
}
