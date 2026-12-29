param(
    [Parameter(Mandatory)][string]$TextFile,
    [Parameter(Mandatory)][string]$WaveFile,
    [string]$Voice = 'Microsoft Hanhan Desktop'
)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Speech
$synth = New-Object System.Speech.Synthesis.SpeechSynthesizer
try {
    $synth.SelectVoice($Voice)
    $synth.SetOutputToWaveFile([IO.Path]::GetFullPath($WaveFile))
    $synth.Speak([IO.File]::ReadAllText($TextFile))
} finally {
    $synth.Dispose()
}
