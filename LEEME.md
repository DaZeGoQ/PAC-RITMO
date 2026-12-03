# PAC-RITMO V10 — Advanced Music Intelligence

Actualización sobre V9. Sustituye los scripts, `requirements.txt` y copia `fondos/` (incluye los recursos de los dos mundos nuevos). Conserva `canciones/`, `portadas/`, `.venv/` y `biblioteca_ritmo.json`; haz una copia de seguridad antes. El ZIP no incluye canciones comerciales, portadas ni datos de usuario.

## Ejecutar en Ubuntu

```bash
cd ~/Documentos/files
source .venv/bin/activate
python -m pip install -r requirements.txt
python pacman_ritmo.py
```

Si aún no tienes entorno: `sudo apt install python3-venv`, `python3 -m venv .venv`, `source .venv/bin/activate`, `python -m pip install -r requirements.txt`. Para caracteres japoneses, chinos y coreanos, instala opcionalmente `sudo apt install fonts-noto-cjk`. El juego busca la fuente de sistema; no se distribuyen archivos de fuentes. Usa `--ventana` si no quieres pantalla completa.

## Menú de inicio

- S: biblioteca musical; P: playlists; V: ajustes de audio; Enter: tutorial; Esc: salir.
- Los botones también funcionan con ratón. La estética mantiene paneles oscuros, violeta y fondo animado.

## Biblioteca

- Flechas ↑↓ seleccionan canción; ←→ cambia artista. `/` busca por título, artista y álbum. TAB cambia orden, F filtra dificultad, U importa MP3, K cambia skin, Supr quita de la biblioteca sin borrar el MP3.
- Enter juega una canción individual. La preescucha se reproduce al destacar una canción durante 0,28 s. F2 silencia música.
- P abre la sección playlists. Q guarda la canción destacada en la playlist activa; no crea duplicados. El nombre activo aparece en la ficha. El álbum ID3 sigue siendo un dato informativo, no un modo de juego.
- La ficha muestra portada real (si existe), título, artista, año, duración, BPM, intensidad y curva musical calculada del audio. Si la fuente de sistema Noto CJK está instalada, se usa para títulos con caracteres japoneses, chinos o coreanos.

## Playlists persistentes

1. Pulsa P en inicio o biblioteca. N crea una lista con nombre; R renombra la seleccionada.
2. Selecciona la lista de destino y pulsa B para volver a la biblioteca. Q agrega cada canción resaltada a esa lista en el orden elegido.
3. P regresa a playlists. TAB o ←→ cambia entre la columna de listas y la columna de canciones. ↑↓ selecciona. Re Pág/Av Pág mueve una pista dentro de la lista. Supr elimina una pista de la lista; si está seleccionado el panel de listas, pide confirmación para eliminar la lista completa. No borra MP3 ni récords.
4. Enter prepara una partida continua con la playlist seleccionada. Puede contener canciones de distintos artistas. Mantiene puntuación, mapa, fondo, ítems y aprendizaje entre pistas. El crossfade PCM lineal es de 1,5 segundos entre pistas. Se genera un WAV temporal en `/tmp`, con un coste aproximado de 10,6 MB por minuto. Se elimina al terminar/cancelar normalmente; tras un cierre forzado se puede borrar `/tmp/pacritmo-album-*.wav` con el juego cerrado.
5. La antigua cola personalizada se migra a `Mi playlist` si aún no hay listas. Los récords del modo continuo se conservan en su clave anterior, `album_records`, por compatibilidad. Las listas y el volumen se guardan al cambiar, no solo al cerrar.

## Escenarios

Siete mundos ilustrados, no fotografías: capas independientes de paisaje con desplazamiento parallax, partículas animadas y objetos móviles. La IA mantiene un mundo por partida; el color del mapa evoluciona con la canción. Ciudad con tráfico y luces, volcán con erupción de partículas en zonas intensas, cueva con transición del exterior nevado a su interior, bosque con hadas que vuelan y océano con olas en movimiento y una criatura que emerge detrás de las olas durante los picos. También desierto fantástico (dunas, arcos de roca y partículas) y cosmos (nebulosa, planeta, estrellas y meteoros). Las animaciones de Undertale se conservan. F4 suaviza la animación. El mapa mantiene la oscuridad controlada por fantasmas en normal/difícil.

## Juego y volumen

Flechas/WASD para mover, Esc pausa, Q abandona desde pausa. F11 cambia pantalla completa, F2 silencia música, F4 suaviza efectos; `,` y `.` ajustan la sincronía. V abre ajustes de audio desde el menú, la biblioteca o la pausa. ↑↓ selecciona el control y ←→ lo ajusta en pasos de 5%; también puedes pulsar la barra con el ratón. La música y los efectos tienen niveles independientes de 0 a 100%, persistentes.

La IA conserva BFS/A*, cambios 2D/3D, skins y adaptación al jugador. Normal/difícil: solo los fantasmas activan el ataque de oscuridad (hasta 90% ambiental, 7/10 segundos); el inicio es visible. El modo fácil no incluye ese ataque. El HUD reserva espacio para el mapa y usa notificaciones compactas. F1 depuración.

## Portadas

Ejemplo: `canciones/Toby Fox - Megalovania.mp3` y `portadas/Toby Fox - Megalovania.jpg`. También admite `portadas/Toby Fox/Megalovania.png`, imágenes junto al MP3 y las incrustadas ID3. Extensiones .jpg, .jpeg, .png, .webp. Usa los nombres exactos, incluidas mayúsculas en Linux. Reinicia después de añadir portadas. Solo se dibujan en biblioteca.

## Motor musical V10

- SoundFile decodifica el audio; SciPy remuestrea a 22,05 kHz. Si SoundFile no admite el MP3, se utiliza el decodificador Pygame. STFT: ventana Hann de 2048 muestras y salto de 512 (~23 ms). NumPy genera filtros Mel (128 bandas) y cromáticos (12 clases); los visualizadores existentes reciben 32 bandas agregadas. HPSS separa componentes armónicos y percusivos mediante medianas y máscaras suaves; no aísla instrumentos ni voces individuales.
- Tempo: autocorrelación local de 12 segundos, continuidad de tempo por programación dinámica y seguimiento de pulsos a partir de ataques. `Song.beat_at()` y `time_at_beat()` sincronizan mutaciones y efectos con esa rejilla; desde V10.3, el desplazamiento utiliza el tempo local interpolado y un reloj de fase separado. BPM y tonalidad son estimaciones; el tempo puede tener ambigüedad de mitad/doble y no se identifica el compás musical automáticamente (la IA sigue actuando cada cuatro pulsos). Con confianza rítmica muy baja usa una rejilla de respaldo a 120 BPM.
- Estructura: novedad multirrasgo, energía, timbre Mel, cromagrama, percusión y densidad de ataques. Agrupa perfiles parecidos, estima dificultad y complejidad, detecta zonas de baja señal, clímax y drops. No etiqueta versos o estribillos con certeza. Los drops anticipan cambios de color hasta 3 segundos; el volcán y el mar también reaccionan al evento detectado. Cada fantasma tiene una sensibilidad musical distinta en normal/difícil, conservando sus rutas A*/BFS, velocidad máxima y aprendizaje del jugador.
- La caché `analisis_musical/*.npz` se crea automáticamente. SHA-256 del contenido y versión del motor invalidan los escaneos en disco; no utiliza pickle. Los análisis de preescucha y playlist se serializan para limitar memoria. Primer escaneo más costoso; siguientes lecturas recuperan el resultado. Puedes eliminar la carpeta de caché con el juego cerrado para reanalizar todo sin perder tus datos. Se mantiene el mínimo de 8 segundos por pista.
- En la biblioteca se muestran, cuando hay espacio, tonalidad, rango de tempo, complejidad y reto estimado, además de la gráfica de energía. No confundir estos índices heurísticos con una dificultad oficial ni con el modo elegido.
- Las cuatro formas disponibles son plano 2D, cilindro, esfera y cubo. En normal/difícil el respaldo del mapa cambia gradualmente de opacidad entre 67–90% y 60–91%, respectivamente (parámetro interno; la composición final usa un alfa máximo de 205/255). Durante clímax sube el contraste. Los efectos suaves F4 elevan el mínimo; el HUD permanece legible. El ataque de oscuridad sigue independiente de la transparencia.

## Validación

Ver `PRUEBAS.txt` para el alcance de las comprobaciones de V10. Pygame no está disponible en el entorno de edición; la validación gráfica interactiva y la reproducción real se deben realizar en Ubuntu.

## Corrección V10.2
El análisis ya no requiere Librosa ni Numba. Instala las dependencias de requirements.txt. F5 reintenta el análisis de la pista seleccionada; se muestra el porcentaje y los errores completos se imprimen en la terminal. El caché anterior se invalida por versión.

## Ajuste V10.3: velocidad musical
Pac-Man avanza dos celdas por pulso según el tempo local estimado (55–210 BPM, suavizado de 0,22 s); los fantasmas avanzan en función de esa misma fase, con su perfil, dificultad, aprendizaje e ítems. El HUD muestra los BPM efectivos del movimiento. Los efectos y cambios de mapa conservan la rejilla de pulsos detectados. No es una sincronización exacta de cada paso con cada ataque. Se conserva la fase al cambiar de pista, y la pausa no acumula pasos. Se retiran triángulo y rombo de las formas del mapa, no de los iconos ni las skins. No cambia el analizador V10.2 ni se invalida la caché.

## V10.4 — Reloj musical unificado

El tempo local suavizado (55–210 BPM, mismo límite de V10.3) gobierna los personajes, los pulsos, los compases, las transiciones de forma, el movimiento de cámara, las paredes, la paleta, los fondos y las animaciones de los ítems. El HUD muestra los BPM efectivos. El reloj acumula pulsos de forma continua, también entre pistas de una playlist; se detiene en pausa. Los golpes reales y las zonas intensas se siguen consultando en el tiempo de audio del análisis, no se sustituyen por un metrónomo.

- Transformación de forma: 2 pulsos musicales; por ejemplo, 1.5 s a 80 BPM, 0.75 s a 160 BPM.
- El laberinto reacciona a golpes fuertes y a pulsos pares incluso cuando no hay percusión destacada (con límite por compás). La IA revisa el mapa cada 4 pulsos y puede regenerarlo en zonas intensas, cambios de sección y periódicamente en secciones estables (12–16 pulsos).
- El tempo también influye moderadamente en la densidad inicial y en los mapas nuevos. Se conserva la comprobación de conectividad.
- Normal y difícil: contraste y transparencia dependen del BPM, energía, actividad musical y rendimiento, con suavizado. Fácil conserva su opacidad habitual.
- Los fondos mantienen el mismo mundo durante una partida; su desplazamiento depende del tempo y la energía. Las erupciones y criaturas conservan los eventos de intensidad. No se recuperan triángulo ni rombo.
- Los segundos de duración de congelación, ralentización, oscuridad, caducidad de ítems, combo y crossfade se mantienen para no reducir su utilidad en música rápida. La aparición de ítems de ayuda sigue el reloj musical. El analizador y su caché no se modifican.

Actualizar desde V10.3: sustituir `pacman_ritmo.py`, `sonido.py` y `nucleo.py`. No borrar la biblioteca ni la caché; no hay nuevas dependencias.

## V10.5 — Velocidad por dificultad (vigente)

Sustituye la sincronización de personajes de V10.3/V10.4. Pac-Man: fácil 3.8 celdas/s; normal 5.4; difícil 6.8–8.6, según habilidad y rendimiento (7.7 al nivel medio). Fantasmas: 58%, 72% y 84–93% de la velocidad del jugador, respectivamente, antes de los ítems. Los valores son tasas nominales de pasos, no distancia efectiva cuando hay paredes. En fácil y normal el aprendizaje modifica estrategia, no velocidad. En difícil también modifica la velocidad. Los ítems conservan sus efectos. El reloj musical sigue gobernando pulsos, cambios del mapa y escenarios; el tiempo de animación visual tiene un piso de 85% y un techo de 165% de la velocidad de referencia para evitar lentitud excesiva. La transparencia sigue adaptándose a la música.

El selector de dificultad usa dos paneles (ficha musical y tres tarjetas verticales), con portada, gráfica de intensidad y velocidad por modo. Flechas, WASD y ratón seleccionan; Enter o el botón Comenzar inician la partida. No hay nuevas dependencias ni cambios al analizador o caché. Sustituir `pacman_ritmo.py` y `nucleo.py` desde V10.4.
