# Advent Calendar
Installer fra FjordHub og tildel brugeren Advent Calendar under brugeradministration. Åbn appen fra hubben for at logge ind. Rollen bruger administrerer egne kalendere. Rollen admin har også adgang til alle kalendere. Opret et særskilt modtagerlogin med udløbsdato under kalenderen. Send brugernavn og link til modtageren, og del startkoden via en separat kanal. Ved første login skal modtageren vælge en ny adgangskode. Adgangen gælder kun den delte kalender og kan tilbagekaldes straks. Modtagerkonti ligger i Advent Calendar. Låger åbner ved midnat i Europe/Copenhagen.
 
## Installation
Åbn bruger serverens lokale IP og app-port over HTTP, indtil du angiver en ekstern adresse i FjordHub. Ved internetadgang skal en HTTPS-proxy videresende til app-porten. Sæt HUB_HTTPS_URL til FjordHubs HTTPS-adresse. FjordHub leverer FJORDHUB_API_KEY. SECRET_KEY skal være mindst 32 tegn med høj entropi, fx fra openssl rand -hex 32. Start med docker compose up -d --build.
 
## Kryptering og backup
SQLCipher krypterer hele databasen, inklusive indeks og metadata. Tekst, tokens, filnavne og filindhold krypteres desuden med Fernet. Serveren dekrypterer indhold ved visning. Adgang med administratorrettigheder eller adgang til serverens nøgle giver mulighed for dekryptering. Beskyt miljøfilen og opbevar en separat, beskyttet nøglebackup. Stop appen før en filbaseret backup af datavolumen. Gendan både volumen og den oprindelige SECRET_KEY. Udskiftning af nøglen kræver migrering. Lågens filer uploades med tus i bidder på 2 MiB og opbevares krypteret i databasen. Gem lågen for at knytte de færdige uploads til den. Når en ny upload starter, ryddes ugemte uploads efter syv dages inaktivitet. Brug krypteret swap eller slå swap fra på værten.

Proxyen skal overskrive X-Forwarded-Proto med https og kun videresende HTTPS-trafik. App-porten er som standard tilgængelig på lokalnettet. Vælg den eksterne HTTPS-adresse ved åbning fra FjordHub.

Under Lagerplacering vælger du mappen til den krypterede database, inklusive vedhæftede filer. NFS mount-hjælperen findes i samme trin. Brug et share med SQLite-kompatibel fillåsning, én appinstans og skriveadgang for UID 10001. Eksisterende Compose-installationer uden CALENDAR_DATA_DIR bruger fortsat deres oprindelige Docker-volumen.
