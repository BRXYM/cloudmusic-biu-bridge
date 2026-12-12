param([Parameter(Mandatory)][string] $OutputPath)

Add-Type -AssemblyName System.Drawing
$sizes = 16, 24, 32, 48, 64, 128, 256
$images = foreach ($size in $sizes) {
    $art = [Drawing.Bitmap]::new($size, $size)
    $drawing = [Drawing.Graphics]::FromImage($art)
    $drawing.SmoothingMode = [Drawing.Drawing2D.SmoothingMode]::AntiAlias
    $drawing.ScaleTransform($size / 256.0, $size / 256.0)
    $background = [Drawing.SolidBrush]::new([Drawing.Color]::FromArgb(104, 63, 201))
    $accent = [Drawing.Pen]::new([Drawing.Color]::White, 14)
    $accent.StartCap = $accent.EndCap = [Drawing.Drawing2D.LineCap]::Round
    $shape = [Drawing.Drawing2D.GraphicsPath]::new()
    $shape.AddArc(6, 6, 88, 88, 180, 90)
    $shape.AddArc(162, 6, 88, 88, 270, 90)
    $shape.AddArc(162, 162, 88, 88, 0, 90)
    $shape.AddArc(6, 162, 88, 88, 90, 90)
    $shape.CloseFigure()
    $drawing.FillPath($background, $shape)
    $drawing.DrawLine($accent, 103, 156, 103, 86)
    $drawing.DrawLine($accent, 167, 136, 167, 67)
    $drawing.DrawLine($accent, 103, 86, 167, 67)
    $drawing.FillEllipse([Drawing.Brushes]::White, 67, 137, 43, 34)
    $drawing.FillEllipse([Drawing.Brushes]::White, 131, 118, 43, 34)
    $buffer = [IO.MemoryStream]::new()
    $art.Save($buffer, [Drawing.Imaging.ImageFormat]::Png)
    ,$buffer.ToArray()
    $buffer.Dispose()
    $shape.Dispose()
    $accent.Dispose()
    $background.Dispose()
    $drawing.Dispose()
    $art.Dispose()
}

$stream = [IO.BinaryWriter]::new([IO.File]::Create($OutputPath))
try {
    $stream.Write([uint16] 0)
    $stream.Write([uint16] 1)
    $stream.Write([uint16] $images.Count)
    $offset = 6 + 16 * $images.Count
    for ($index = 0; $index -lt $images.Count; $index++) {
        $sizeByte = [byte] ($sizes[$index] % 256)
        $stream.Write($sizeByte)
        $stream.Write($sizeByte)
        $stream.Write([uint16] 0)
        $stream.Write([uint16] 1)
        $stream.Write([uint16] 32)
        $stream.Write([uint32] $images[$index].Length)
        $stream.Write([uint32] $offset)
        $offset += $images[$index].Length
    }
    foreach ($png in $images) { $stream.Write([byte[]] $png) }
}
finally { $stream.Dispose() }
