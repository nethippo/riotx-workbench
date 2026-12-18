import com.google.gson.GsonBuilder;
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.sql.*;
import java.util.*;

/** Read-only metadata and sample queries. Credentials never enter argv or output. */
public final class ImportCatalog {
    static String env(String key) { return System.getenv(key); }
    static void emit(Object value) {
        new java.io.PrintStream(System.out,true,java.nio.charset.StandardCharsets.UTF_8).println(new GsonBuilder().serializeNulls().create().toJson(value));
    }
    static void fail(String code) { emit(Map.of("error",code)); }
    static List<String> databases(Connection c, boolean mysql) throws SQLException {
        TreeSet<String> names = new TreeSet<>();
        names.add(c.getCatalog());
        // Some otherwise readable accounts cannot enumerate databases.
        try (Statement st = c.createStatement()) {
            st.setQueryTimeout(6);
            try (ResultSet r = st.executeQuery(mysql ? "SHOW DATABASES" :
                    "SELECT datname FROM pg_database WHERE datallowconn AND NOT datistemplate " +
                    "AND has_database_privilege(datname, 'CONNECT')")) {
                while (r.next()) {
                    String name = r.getString(1);
                    if (mysql && Set.of("mysql","sys","information_schema","performance_schema").contains(name)) continue;
                    if (name.matches("[a-zA-Z0-9_-]{1,128}")) names.add(name);
                }
            }
        } catch (SQLException denied) {
            if (!String.valueOf(denied.getSQLState()).startsWith("42")) throw denied;
        }
        return new ArrayList<>(names);
    }
    /** Stream server-generated SELECTs to the private conversion stage. Never truncate values. */
    static void stream(Connection c) throws Exception {
        c.setAutoCommit(false);
        var gson = new GsonBuilder().serializeNulls().create();
        var out = new BufferedWriter(new OutputStreamWriter(System.out, StandardCharsets.UTF_8));
        long count = 0;
        try (Statement s = c.createStatement(ResultSet.TYPE_FORWARD_ONLY,ResultSet.CONCUR_READ_ONLY)) {
            s.setFetchSize(Integer.parseInt(env("WB_FETCH")));
            s.setQueryTimeout(Integer.parseInt(env("WB_TIMEOUT")));
            try (ResultSet r = s.executeQuery(env("WB_QUERY"))) {
                ResultSetMetaData md = r.getMetaData();
                String[] row = new String[md.getColumnCount()];
                while (r.next()) {
                    for (int i=0;i<row.length;i++) row[i]=r.getString(i+1);
                    out.write(gson.toJson(row));
                    out.newLine();
                    count++;
                }
            }
        }
        out.flush();
        emit(Map.of("records",count));
    }
    static void inspect(Connection c) throws Exception {
        String product = env("WB_PRODUCT"), schema = env("WB_SCHEMA"), table = env("WB_TABLE");
        boolean mysql = product.equals("mysql");
        c.setReadOnly(true);
        if (env("WB_ACTION").equals("stream")) {
            stream(c);
            return;
        }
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
                boolean more = false;
                try (ResultSet r = md.getTables(c.getCatalog(), null, "%", new String[]{"TABLE"})) {
                    while (r.next()) {
                        String owner = mysql ? c.getCatalog() : r.getString("TABLE_SCHEM");
                        if (owner == null || owner.equals("pg_catalog") || owner.equals("information_schema")) continue;
                        if (tables.size() == 5000) { more = true; break; }
                        tables.add(Map.of("schema",owner, "table",r.getString("TABLE_NAME")));
                    }
                }
                emit(Map.of("tables",tables,"database",c.getCatalog(),"databases",databases(c,mysql),"limited",more));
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
            Map<String,String> types = new LinkedHashMap<>();
            try (ResultSet r=md.getColumns(cat,mysql?null:schema,table,"%")) {
                while (r.next()) if (table.equals(r.getString("TABLE_NAME")) &&
                    (mysql || schema.equals(r.getString("TABLE_SCHEM")))) {
                    String name=r.getString("COLUMN_NAME");
                    columns.add(name);
                    String type = r.getString("TYPE_NAME");
                    if (mysql && "BIT".equalsIgnoreCase(type) && r.getInt("COLUMN_SIZE")==1) type="BIT(1)";
                    types.put(name, type);
                }
            }
            Map<String,Object> result=new LinkedHashMap<>();
            result.put("columns",columns);
            result.put("keys",keys.values());
            result.put("types",types);
            String query=env("WB_QUERY"); // Generated only by the server from checked identifiers.
            if (!query.isEmpty()) {
                List<Object> rows=new ArrayList<>();
                Set<String> abbreviated=new HashSet<>();
                s.setMaxRows(20);
                try (ResultSet r=s.executeQuery(query+" LIMIT 20")) {
                    ResultSetMetaData m=r.getMetaData();
                    while (r.next()) {
                        Map<String,Object> row=new LinkedHashMap<>();
                        for(int i=1;i<=m.getColumnCount();i++) {
                            String v=r.getString(i);
                            if(v!=null && v.length()>256) {
                                abbreviated.add(m.getColumnLabel(i));
                                v=v.substring(0,256)+"…";
                            }
                            row.put(m.getColumnLabel(i),v);
                        }
                        rows.add(row);
                    }
                }
                result.put("rows",rows);
                result.put("abbreviated",abbreviated);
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
