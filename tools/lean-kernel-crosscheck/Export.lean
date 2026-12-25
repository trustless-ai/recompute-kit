import LeanExport.Basic

/-!
For `bin/lean-kernel-crosscheck`: exports every declaration of the given modules, each with all it relies on, down to
Lean's own library, in the NDJSON format that other kernels read. The writer is Lean's own exporter (lean4export,
`LeanExport/Basic.lean`, Apache-2.0, Lean FRO), taken unchanged from the Lean 4.35.0 release and compiled with the
project's Lean. This file is CC0-1.0, Echo-Merlini.

  export MODULE…   writes the export to standard output

Only the modules named are searched for declarations; what they rely on comes along, so the export is closed.
Internal names (auxiliary definitions) are not asked for by name, as in lean4export's own default, but any that a
declaration uses is exported with it.
-/
open Lean LeanExport

def main (args : List String) : IO UInt32 := do
  initSearchPath (← findSysroot)
  let mods := args.toArray.filterMap fun m => (Syntax.decodeNameLit ("`" ++ m))
  if mods.size != args.length || mods.isEmpty then
    IO.eprintln "usage: export MODULE…"
    return 2
  let env ← importModules (mods.map ({ module := · })) {}
  let wanted : NameSet := mods.foldl (·.insert ·) {}
  let names := env.constants.toList.filterMap fun (n, _) =>
    if n.isInternal then none else
    match env.getModuleIdxFor? n with
    | some i => if wanted.contains env.header.moduleNames[i.toNat]! then some n else none
    | none => none
  -- sorted, so the same modules give the same export, byte for byte
  let names := (names.toArray.qsort fun a b => Name.lt a b).toList
  if names.isEmpty then
    IO.eprintln "no declarations found in the given modules"
    return 2
  IO.eprintln s!"exporting {names.length} declarations of {mods.size} modules, with all they rely on"
  dumpEnv env (some names) []
  return 0
