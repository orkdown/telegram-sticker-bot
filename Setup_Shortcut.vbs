Set oWS = WScript.CreateObject("WScript.Shell")
sLinkFile = oWS.SpecialFolders("Desktop") & "\Telegram Sticker Bot.lnk"
Set oLink = oWS.CreateShortcut(sLinkFile)
oLink.TargetPath = oWS.CurrentDirectory & "\StickerBot.exe"
oLink.WorkingDirectory = oWS.CurrentDirectory
oLink.Description = "Telegram Sticker Bot Control Center"
oLink.Save
MsgBox "Desktop shortcut created successfully!", vbInformation, "Telegram Sticker Bot"
