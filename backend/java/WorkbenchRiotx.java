import com.redis.riot.Riotx;
import picocli.CommandLine;
import picocli.CommandLine.Model.OptionSpec;
import java.util.Map;

/** RIOTX 2.0 reactive commands omit the environment defaults of legacy commands.
 * Supply credentials to the existing parser in memory; never put them in argv,
 * a file, help output, or a second command implementation. */
public final class WorkbenchRiotx extends Riotx {
    private static final Map<String, String> CREDENTIALS = Map.of(
        "--jdbc-user", "RIOT_JDBC_USER", "--jdbc-pass", "RIOT_JDBC_PASS",
        "--source-user", "RIOT_SOURCE_USER", "--source-pass", "RIOT_SOURCE_PASS",
        "--target-user", "RIOT_TARGET_USER", "--target-pass", "RIOT_TARGET_PASS");
    @Override
    protected CommandLine commandLine() {
        CommandLine root = super.commandLine();
        for (String name : new String[]{"sync", "pubsub", "db-import"}) {
            CommandLine sub = root.getSubcommands().get(name);
            if (sub == null) continue;
            CommandLine.IDefaultValueProvider prior = sub.getDefaultValueProvider();
            sub.setDefaultValueProvider(arg -> {
                if (arg instanceof OptionSpec) {
                    for (String option : ((OptionSpec) arg).names()) {
                        String variable = CREDENTIALS.get(option);
                        if (variable != null) return System.getenv(variable);
                    }
                }
                return prior == null ? null : prior.defaultValue(arg);
            });
        }
        return root;
    }
    public static void main(String[] args) {
        System.exit(new WorkbenchRiotx().run(args));
    }
}
