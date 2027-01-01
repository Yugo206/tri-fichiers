; Installateur (Inno Setup) : ISCC /DAppVersion=1.4.0 installer\TriFichiers.iss
; Installation pour l'utilisateur seul : pas de mot de passe administrateur, et le programme
; peut ensuite se mettre à jour tout seul.
#ifndef AppVersion
  #error Indiquer la version : /DAppVersion=x.y.z
#endif

[Setup]
AppId=TriFichiers
AppName=Tri Fichiers
AppVersion={#AppVersion}
AppVerName=Tri Fichiers {#AppVersion}
AppPublisher=Yugo206
AppPublisherURL=https://github.com/Yugo206/tri-fichiers
DefaultDirName={localappdata}\Programs\Tri Fichiers
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
DisableDirPage=yes
DisableProgramGroupPage=yes
DisableReadyPage=yes
WizardStyle=modern
SetupIconFile=..\assets\icon.ico
UninstallDisplayIcon={app}\TriFichiers.exe
UninstallDisplayName=Tri Fichiers {#AppVersion}
; Même nom que MUTEX_NAME (trifichiers/installation.py) : demande de fermer le programme s'il est ouvert.
AppMutex=TriFichiersInstalle
CloseApplications=no
Compression=lzma2/max
SolidCompression=yes
OutputDir=..\dist
OutputBaseFilename=TriFichiers-Installation

[Languages]
Name: "fr"; MessagesFile: "compiler:Languages\French.isl"

[Messages]
; Une seule page avant l'installation : autant qu'elle soit claire
fr.WizardSelectTasks=Installer Tri Fichiers
fr.SelectTasksDesc=C'est rapide, et il n'y a rien d'autre à régler.
fr.SelectTasksLabel2=Tri Fichiers sera ajouté au menu Démarrer.
fr.ButtonNext=&Installer
fr.FinishedHeadingLabel=Tri Fichiers est installé
fr.FinishedLabel=Tu peux l'ouvrir depuis le menu Démarrer. Il se mettra à jour tout seul.
fr.FinishedLabelNoIcons=Tu peux l'ouvrir depuis le menu Démarrer. Il se mettra à jour tout seul.
fr.ClickFinish=

[Tasks]
Name: "bureau"; Description: "Mettre une icône sur le Bureau"

[InstallDelete]
; Réinstallation par-dessus une autre version
Type: filesandordirs; Name: "{app}\bin-*"
Type: files; Name: "{app}\TriFichiers.new.*"
Type: files; Name: "{app}\TriFichiers.old.exe"

[Files]
Source: "..\dist\installee\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{autoprograms}\Tri Fichiers"; Filename: "{app}\TriFichiers.exe"
Name: "{autodesktop}\Tri Fichiers"; Filename: "{app}\TriFichiers.exe"; Tasks: bureau

[Run]
Filename: "{app}\TriFichiers.exe"; Description: "Ouvrir Tri Fichiers"; Flags: postinstall nowait skipifsilent

[UninstallDelete]
; Les versions arrivées par mise à jour ne sont pas connues de l'installateur
Type: filesandordirs; Name: "{app}\bin-*"
Type: files; Name: "{app}\TriFichiers.exe"
Type: files; Name: "{app}\TriFichiers.new.*"
Type: files; Name: "{app}\TriFichiers.old.exe"
Type: dirifempty; Name: "{app}"
