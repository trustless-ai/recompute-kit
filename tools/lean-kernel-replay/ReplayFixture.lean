import Lean

/-!
A theorem that the kernel never checked, for `replay.sh`: its type is `False`, its proof `True.intro`.
leanchecker must reject it when it replays this module. (Same idea as EthLib's `scripts/ReplayFixture.lean`, CC0.)
-/

open Lean Elab Command

set_option debug.skipKernelTC true in
run_cmd liftCoreM <| addDecl <| .thmDecl {
  name := `ReplayFixture.unchecked
  levelParams := []
  type := mkConst ``False
  value := mkConst ``True.intro }
