import java.io.*;
import java.util.*;
import tlc2.tool.impl.ModelConfig;
import util.SimpleFilenameToStream;

public class ConfigList {
    private static String join(tlc2.util.Vect<?> list) {
        List<String> s = new ArrayList<>();
        for (int i=0;i<list.size();i++) s.add(list.elementAt(i).toString());
        return String.join(",",s);
    }
    public static void main(String[] args) throws Exception {
        BufferedReader in=new BufferedReader(new InputStreamReader(System.in));
        SimpleFilenameToStream resolver = new SimpleFilenameToStream();
        String path;
        while ((path=in.readLine())!=null) {
            try {
                ModelConfig cfg=new ModelConfig(path,resolver);
                cfg.parse();
                System.out.println("CFG\t"+path+"\t"+join(cfg.getInvariants())+"\t"+join(cfg.getProperties()));
            } catch (Exception e) {
                System.out.println("SKIP\t"+path);
            }
        }
    }
}
