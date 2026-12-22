import java.lang.instrument.*;
import java.security.ProtectionDomain;
import jdk.internal.org.objectweb.asm.*;

/** One read-only return probe, specific to the state-invariant path in the tested TLC build. */
public final class CheckObserver {
    public static void premain(String arg, Instrumentation inst) {
        inst.addTransformer(new ClassFileTransformer() {
            @Override
            public byte[] transform(ClassLoader loader, String name, Class<?> cls, ProtectionDomain domain, byte[] bytes) {
                if (!"tlc2/tool/impl/Tool".equals(name)) return null;
                ClassReader reader = new ClassReader(bytes);
                ClassWriter writer = new ClassWriter(reader, ClassWriter.COMPUTE_MAXS);
                reader.accept(new ClassVisitor(Opcodes.ASM8, writer) {
                    public MethodVisitor visitMethod(int flags, String method, String sig, String generics, String[] errors) {
                        MethodVisitor original = super.visitMethod(flags, method, sig, generics, errors);
                        if (!method.equals("isValid") || !sig.equals("(Ltlc2/tool/Action;Ltlc2/tool/TLCState;)Z")) return original;
                        return new MethodVisitor(Opcodes.ASM8, original) {
                            public void visitInsn(int opcode) {
                                if (opcode == Opcodes.IRETURN) {
                                    // Leave the actual returned boolean untouched.
                                    super.visitInsn(Opcodes.DUP);
                                    super.visitVarInsn(Opcodes.ALOAD, 0);
                                    super.visitVarInsn(Opcodes.ALOAD, 1);
                                    super.visitVarInsn(Opcodes.ALOAD, 2);
                                    super.visitMethodInsn(Opcodes.INVOKESTATIC, "WatchEvents", "returned",
                                        "(ZLtlc2/tool/impl/Tool;Ltlc2/tool/Action;Ltlc2/tool/TLCState;)V", false);
                                }
                                super.visitInsn(opcode);
                            }
                        };
                    }
                }, 0);
                return writer.toByteArray();
            }
        });
    }
}
