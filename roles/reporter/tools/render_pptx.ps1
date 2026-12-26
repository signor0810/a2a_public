# PowerPoint COM worker for render_pptx.py. Do not call directly; use render_pptx.py.
# Modes:
#   png     : one PNG per slide -> <Out>\slide-NN.png, width <Width> px (height from the slide ratio)
#   pdf     : whole deck -> <Out> (a .pdf path)
#   pptx    : any deck PowerPoint can open (.ppt, .pptx, .potx...) -> <Out> (a .pptx path)
# Prints one line per slide in png mode: "<n>\t<hidden 0|1>\t<png path>".
param(
  [Parameter(Mandatory)][ValidateSet("png", "pdf", "pptx")][string]$Mode,
  [Parameter(Mandatory)][string]$In,
  [Parameter(Mandatory)][string]$Out,
  [int]$Width = 1600
)
$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [Text.Encoding]::UTF8

# PowerPoint is single-instance: every agent on this machine shares one process.
# Serialize renders across processes, and never Quit an instance someone else is using.
$mutex = New-Object Threading.Mutex($false, "Global\a2a_reporter_powerpoint")
if (-not $mutex.WaitOne([TimeSpan]::FromMinutes(5))) { throw "timed out waiting for another PowerPoint render" }
$app = $null; $pres = $null; $userOwned = $true
try {
  $app = New-Object -ComObject PowerPoint.Application
  # An instance the user opened is visible; one started by automation is not (and may be a previous render still exiting).
  $userOwned = ($app.Visible -ne 0)
  # Open(FileName, ReadOnly=-1, Untitled=0, WithWindow=0)
  $pres = $app.Presentations.Open($In, -1, 0, 0)
  switch ($Mode) {
    "png" {
      New-Item -ItemType Directory -Force $Out | Out-Null
      Get-ChildItem $Out -Filter "slide-*.png" | Remove-Item -Force
      $w = $Width
      $h = [int][Math]::Round($Width * $pres.PageSetup.SlideHeight / $pres.PageSetup.SlideWidth)
      $pad = [Math]::Max(2, "$($pres.Slides.Count)".Length)
      foreach ($s in $pres.Slides) {
        $n = $s.SlideIndex
        $file = Join-Path $Out ("slide-{0}.png" -f "$n".PadLeft($pad, "0"))
        $s.Export($file, "PNG", $w, $h)
        $hidden = if ($s.SlideShowTransition.Hidden) { 1 } else { 0 }
        "$n`t$hidden`t$file"
      }
    }
    "pdf"  { $pres.SaveAs($Out, 32); $Out }   # ppSaveAsPDF
    "pptx" { $pres.SaveAs($Out, 24); $Out }   # ppSaveAsOpenXMLPresentation
  }
}
finally {
  if ($pres) { $pres.Close() }
  if ($app -and -not $userOwned -and $app.Presentations.Count -eq 0) { $app.Quit() }
  if ($app) { [void][Runtime.InteropServices.Marshal]::ReleaseComObject($app) }
  $mutex.ReleaseMutex()
}
