function str.color
    set n (for char in (string split '' "$argv")
      printf %d\\n \'$char
  end | lines.sum)

    set hue (math "$n % 360")
    echo $hue
end
