import java.io.*;
import java.nio.file.*;
import java.util.*;
import tlc2.tool.*;
import tlc2.tool.impl.Tool;
import tlc2.util.Context;
import tlc2.value.impl.*;
import tla2sany.semantic.ExprNode;

/** Store first evidence per outcome. An ordinal is local to one TLC process, not a path. */
public final class WatchEvents {
    private static PrintWriter log;
    private static boolean disabled;
    private static String[] names;
    private static final IdentityHashMap<Action,Integer> ids = new IdentityHashMap<>();
    private static ExprNode expression;
    private static TLCState current;
    private static long visit;
    private static int previous;
    private static boolean[] matches, reached, together;
    private static int[] results, jointSize, seenNow;
    private static int[][] outcomes, associated;
    private static String[] falseNow;
    private static final int FALSE = 2, TRUE = 1;

    private static void open(Tool tool) throws IOException {
        log = new PrintWriter(Files.newBufferedWriter(Path.of(System.getProperty("watch.log"))), true);
        String spec = System.getProperty("watch.associations","");
        String[] associations = spec.isEmpty() ? new String[0] : spec.split(";",-1);
        names = tool.getInvNames();
        Action[] acts = tool.getInvariants();
        if (names.length == 0 || (associations.length>0 && !names[0].equals("WatchEnter")) || names.length != acts.length)
            throw new IllegalStateException("Unsupported TLC invariant order "+Arrays.toString(names));
        if (associations.length>0) expression = tool.getModule(tool.getRootName()).getOpDef("WatchPredicates").getBody();
        int n = associations.length;
        falseNow = new String[n];
        reached = new boolean[n]; together = new boolean[n]; matches = new boolean[n];
        seenNow = new int[n]; jointSize = new int[n]; results = new int[names.length];
        outcomes = new int[names.length][n]; associated = new int[names.length][];
        List<Set<String>> wanted = new ArrayList<>();
        for (int j=0;j<n;j++) {
            Set<String> group = new HashSet<>(Arrays.asList(associations[j].split(",")));
            wanted.add(group); jointSize[j]=group.size();
        }
        Set<String> known=new HashSet<>();
        for (int i=0;i<names.length;i++) {
            if (!known.add(names[i]) || ids.put(acts[i],i)!=null)
                throw new IllegalArgumentException("Ambiguous invariant mapping");
            ArrayList<Integer> selected = new ArrayList<>();
            for(int j=0;j<n;j++) if(wanted.get(j).contains(names[i])) selected.add(j);
            associated[i]=selected.stream().mapToInt(Integer::intValue).toArray();
        }
        for (Object item: Collections.list(tool.getModelConfig().getInvariants().elements()))
            log.println("DECLARED\t"+item);
        for (Object item: Collections.list(tool.getModelConfig().getProperties().elements()))
            log.println("TEMPORAL\t"+item);
        log.println("ORDER\t"+String.join("\t",names));
    }

    public static synchronized void returned(boolean value, Tool tool, Action action, TLCState state) {
        if (disabled) return;
        try {
            if (log==null) open(tool);
            Integer index=ids.get(action);
            if (index==null) return;
            int i=index;
            if (i==0 && expression!=null) {
                current=state; visit++; previous=0;
                TupleValue tuple=(TupleValue) tool.eval(expression, Context.Empty, state);
                if (tuple.elems.length!=matches.length) throw new IllegalStateException("Wrong number of predicates");
                Arrays.fill(seenNow,0);
                Arrays.fill(falseNow, "");
                for (int j=0;j<matches.length;j++) {
                    matches[j]=((BoolValue)tuple.elems[j]).val;
                    if(matches[j] && !reached[j]) {
                        reached[j]=true;
                        log.println("SEEN\t"+j+"\t"+visit+"\t"+state.getLevel());
                    }
                }
                return;
            }
            if (i==0) {current=state; visit++; previous=-1;}
            if (current!=state || i<=previous) throw new IllegalStateException("No matching state observation");
            previous=i;
            int bit=value ? TRUE : FALSE;
            if ((results[i]&bit)==0) {
                results[i]|=bit;
                log.println("RESULT\t"+i+"\t"+value+"\t"+visit+"\t"+state.getLevel());
            }
            for (int j:associated[i]) if (matches[j]) {
                if ((outcomes[i][j]&bit)==0) {
                    outcomes[i][j]|=bit;
                    log.println("CHECK\t"+j+"\t"+i+"\t"+value+"\t"+visit+"\t"+state.getLevel());
                }
                // Do not infer the result of the first joint visit from other visits.
                if (!value && !together[j]) {
                    falseNow[j] += (falseNow[j].isEmpty() ? "" : ",") + names[i];
                }
                if (!together[j] && ++seenNow[j]==jointSize[j]) {
                    together[j]=true;
                    log.println("JOINT\t"+j+"\t"+visit+"\t"+state.getLevel()+"\t"+falseNow[j]);
                }
            }
        } catch (Exception | LinkageError failure) {
            disabled=true;
            if(log!=null) log.println("INVALID\t"+failure.toString().replace('\n',' '));
            System.err.println("Watch unavailable: "+failure);
        }
    }
}
