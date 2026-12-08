"""English for coopnet's own log lines (loglang.py), when the game's log
language is English (loggsprak.txt, switched in the Multiplayer menu).

Each key is a print's text as coopnet.py and the others write it, with {}
where a value goes; the value is the same in English, in the same place.
Words are values the code writes itself (yes/no). A line without an entry
stays Swedish; test_coopnet_loglang.py fails for a print without one.
"""

LINES = {
    # steam.py diag(), the value of "länk {}: {}": matched whole, as it is longer.
    "coopnet: länk {}: läge {}, ping {} ms, takt {} B/s, väntar {}+{} B, okvitterat {} B, kötid {} ms, ut {} B/s":
        "coopnet: link {}: state {}, ping {} ms, rate {} B/s, waiting {}+{} B, unacked {} B, queue time {} ms, out {} B/s",
    "coopnet: länk {}: ingen GetSessionConnectionInfo": "coopnet: link {}: no GetSessionConnectionInfo",
    "coopnet: LAN saknas: {}": "coopnet: no LAN: {}",
    "coopnet: Steam saknas: {}": "coopnet: no Steam: {}",
    "coopnet: Steam-sessionen med {} bröts": "coopnet: the Steam session with {} broke",
    "coopnet: Steam-sessionen till värden bröts, lämnar sessionen": "coopnet: the Steam session to the host broke, leaving the session",
    "coopnet: felrapport {} misslyckades: {}": "coopnet: bug report {} failed: {}",
    "coopnet: felrapport {} skickad ({} byte)": "coopnet: bug report {} sent ({} bytes)",
    "coopnet: fildel till spelare {} vägrades (resultat {}), väntar": "coopnet: file chunk to player {} refused (result {}), waiting",
    "coopnet: filrad ignoreras: {}": "coopnet: file line ignored: {}",
    "coopnet: världsfilen kunde inte tas emot: {}": "coopnet: the world file could not be taken: {}",
    "coopnet: förra körningen sparades aldrig, last byggd av prev-loggarna": "coopnet: the last run was never saved, built from the prev logs",
    "coopnet: {} gamla kraschfiler borttagna (de 2 senaste behålls)": "coopnet: {} old crash files removed (the 2 newest are kept)",
    "coopnet: förra körningens loggar gick inte att spara: {}": "coopnet: the last run's logs could not be saved: {}",
    "coopnet: ingen spelare {} att sparka ut": "coopnet: no player {} to kick",
    "coopnet: hejdå till värden skickat (kvitterat: {})": "coopnet: goodbye sent to the host (acknowledged: {})",
    "coopnet: installerade {} i {}": "coopnet: installed {} in {}",
    "coopnet: installerar {}: {}": "coopnet: installing {}: {}",
    "coopnet: kunde inte starta spelet igen: {}": "coopnet: could not start the game again: {}",
    "coopnet: köer {}, hålls {}": "coopnet: queues {}, held {}",
    "coopnet: länk {}: {}": "coopnet: link {}: {}",
    "coopnet: länken till {} är fri igen ({} rader väntar)": "coopnet: the link to {} is free again ({} lines waiting)",
    "coopnet: länken till {} är full ({} B, {} ms), rader hålls": "coopnet: the link to {} is full ({} B, {} ms), lines held",
    "coopnet: packad ram från {} kastas ({})": "coopnet: packed frame from {} dropped ({})",
    "coopnet: rad {} på {} byte är för lång, kastas": "coopnet: line {} of {} bytes is too long, dropped",
    "coopnet: ram på {} byte till {} för stor, kastas": "coopnet: frame of {} bytes to {} too big, dropped",
    "coopnet: ramar {} KB som {} KB ({} %)": "coopnet: frames {} KB as {} KB ({} %)",
    "coopnet: senaste version {}, egen {}": "coopnet: latest version {}, own {}",
    "coopnet: sessionen gick inte att spara: {}": "coopnet: the session could not be saved: {}",
    "coopnet: sessionen sparad i {} (krasch: {}, exitkod {})": "coopnet: session saved in {} (crash: {}, exit code {})",
    "coopnet: skickar {} som {} till {}": "coopnet: sending {} as {} to {}",
    "coopnet: skickat {}, mottaget {}, vidare {}, roll {}, spelare {}": "coopnet: sent {}, received {}, passed on {}, role {}, players {}",
    "coopnet: spelare {} ansluten ({}), {}/{}": "coopnet: player {} connected ({}), {}/{}",
    "coopnet: spelare {} borta ({}), {}/{}": "coopnet: player {} gone ({}), {}/{}",
    "coopnet: spelare {} hinner inte med ({} rader väntar), kopplas bort": "coopnet: player {} cannot keep up ({} lines waiting), disconnected",
    "coopnet: spelare {} sparkas ut av värden ({})": "coopnet: player {} kicked by the host ({})",
    "coopnet: spelet har stängts, avslutar": "coopnet: the game has closed, exiting",
    "coopnet: spelet har stängts, avslutar (städning {} s, rapportsändning {} s)":
        "coopnet: the game has closed, exiting (cleanup {} s, report upload {} s)",
    "coopnet: spelet är borta, städar": "coopnet: the game is gone, cleaning up",
    "coopnet: sändfel till {}: errno {}, {} byte": "coopnet: send error to {}: errno {}, {} bytes",
    "coopnet: tog emot {}": "coopnet: received {}",
    "coopnet: trasig fildel ignoreras: {}": "coopnet: broken file chunk ignored: {}",
    "coopnet: uppdatering: {}": "coopnet: update: {}",
    "coopnet: uppdateringen kunde inte installeras: {}": "coopnet: the update could not be installed: {}",
    "coopnet: uppdateringen ändrades efter nedladdningen, installeras inte: {}": "coopnet: the update changed after the download, not installed: {}",
    "coopnet: uppströmmen fri igen, filer utan gräns": "coopnet: uplink free again, files uncapped",
    "coopnet: uppströmmen full, filer dras ner till {} KB/s": "coopnet: uplink full, files capped at {} KB/s",
    "coopnet: vakt väntar: {}": "coopnet: guard waiting: {}",
    "coopnet: tangentläsaren hittar inte spelets process, läser inga tangenter":
        "coopnet: the key reader cannot find the game's process, reads no keys",
    "coopnet: vaktens manifest gick inte att läsa, valvet flyttat till {}": "coopnet: the guard's manifest could not be read, the vault moved to {}",
    "coopnet: vakten kunde inte stängas av, försöker igen: {}": "coopnet: the guard could not be turned off, trying again: {}",
    "coopnet: vakten kunde inte slås på: {}": "coopnet: the guard could not be turned on: {}",
    "coopnet: vakten återställde {}": "coopnet: the guard restored {}",
    "coopnet: {} rader till spelare {} har väntat i {} s": "coopnet: {} lines to player {} have waited for {} s",
    "coopnet: {} till spelare {} klar på {} s ({} KB/s), vägrade {}, omsända {}, omköade {}, gäster {}, neddragningar för full uppström {}": "coopnet: {} to player {} done in {} s ({} KB/s), refused {}, resent {}, requeued {}, guests {}, cuts for a full uplink {}",
    "coopnet: återställde singleplayer-filer från förra sessionen: {}": "coopnet: restored singleplayer files from the last session: {}",
}

WORDS = {
    "ja": "yes",
    "nej": "no",
}
