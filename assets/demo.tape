# Reproducible Charm VHS demo tape for RigTop README hero GIF.
# Run with: vhs assets/demo.tape

Output assets/rigtop-demo.gif
Set FontFamily "Cascadia Mono"
Set FontSize 14
Set Width 1200
Set Height 760
Set Theme "Catppuccin Mocha"
Set Padding 14
Set TypingSpeed 45ms

Type "rigtop"
Enter
Sleep 2.5s

# Focus GPU 0 to highlight NVLink partner
Type "0"
Sleep 2s

# Switch to GPU 5
Type "5"
Sleep 2s

# Open per-GPU history chart grid and cycle to VRAM temps
Type "h"
Sleep 1.5s
Type "mmm"
Sleep 2.5s

# Close charts, open GPU process dock showing [peer] dimming
Type "h"
Sleep 0.6s
Type "g"
Sleep 2.5s

# Open Panels toggle menu and hide RAM/CPU to demonstrate live reflow
Type "g"
Sleep 0.5s
Type "v"
Sleep 1.5s
Type "13"
Sleep 1.5s
Type "v"
Sleep 2s
Type "q"
Sleep 0.5s
