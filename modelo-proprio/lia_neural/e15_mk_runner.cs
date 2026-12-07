using System; using System.Linq; using System.Reflection; using System.IO; using System.Collections.Generic;
public static class Runner {
  public static int Main(string[] a) {
    var dir = Path.GetDirectoryName(Path.GetFullPath(a[0]));
    var extra = a.Skip(1).ToArray();
    AppDomain.CurrentDomain.AssemblyResolve += (s, e) => {
      var n = new AssemblyName(e.Name).Name + ".dll";
      foreach (var d in new[]{dir}.Concat(extra)) { var p = Path.Combine(d, n); if (File.Exists(p)) return Assembly.LoadFrom(p); }
      return null; };
    var asm = Assembly.LoadFrom(a[0]); int ok = 0, fail = 0;
    Type[] tipos; try { tipos = asm.GetTypes(); } catch (ReflectionTypeLoadException ex) { tipos = ex.Types.Where(t => t != null).ToArray(); }
    foreach (var t in tipos.Where(t => t.GetCustomAttributes().Any(x => x.GetType().Name == "TestFixtureAttribute") || t.GetMethods().Any(m => m.GetCustomAttributes().Any(x => x.GetType().Name == "TestAttribute" || x.GetType().Name == "TestCaseAttribute"))).OrderBy(t => t.FullName)) {
      var ms = t.GetMethods();
      Func<string, MethodInfo[]> com = n => ms.Where(m => m.GetCustomAttributes().Any(x => x.GetType().Name == n)).ToArray();
      foreach (var m in ms.OrderBy(m => m.Name)) {
        var casos = new List<object[]>();
        foreach (var at in m.GetCustomAttributes()) {
          var nm = at.GetType().Name;
          if (nm == "TestAttribute") casos.Add(new object[0]);
          else if (nm == "TestCaseAttribute") casos.Add((object[])at.GetType().GetProperty("Arguments").GetValue(at));
        }
        foreach (var args in casos) {
          var nome = t.FullName + "." + m.Name + (args.Length > 0 ? "(" + string.Join(",", args) + ")" : "");
          object inst = null; string erro = null;
          try {
            inst = m.IsStatic ? null : Activator.CreateInstance(t);
            foreach (var s in com("SetUpAttribute")) s.Invoke(inst, null);
            var ps = m.GetParameters(); var conv = new object[ps.Length];
            for (int i = 0; i < ps.Length; i++) conv[i] = args[i] == null ? null : (ps[i].ParameterType.IsInstanceOfType(args[i]) ? args[i] : Convert.ChangeType(args[i], ps[i].ParameterType));
            var r = m.Invoke(inst, conv);
            if (r is System.Collections.IEnumerator en) { int k = 0; while (en.MoveNext() && k++ < 100000) {} }
          } catch (TargetInvocationException ex) { var ie = ex.InnerException; erro = ie.GetType().Name + ": " + (ie.Message ?? "").Split('\n')[0]; }
          catch (Exception ex) { erro = ex.GetType().Name + ": " + (ex.Message ?? "").Split('\n')[0]; }
          finally { try { foreach (var s in com("TearDownAttribute")) s.Invoke(inst, null); } catch {} }
          if (erro == null) { ok++; Console.WriteLine("PASS " + nome); } else if (erro.StartsWith("SuccessException")) { ok++; Console.WriteLine("PASS " + nome); } else { fail++; Console.WriteLine("FAIL " + nome + " :: " + erro); }
        }
      }
    }
    Console.WriteLine($"TOTAL {ok + fail} PASS {ok} FAIL {fail}"); return fail == 0 ? 0 : 1;
  }
}
