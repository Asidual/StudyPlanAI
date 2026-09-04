// Maps an ApiError (see api.js) to a message an Italian reader can act on. Every page that
// shows a server error to the user goes through this, so the wording stays consistent and the
// English text from a raw ApiError.message never reaches the screen.

export function friendlyError(e) {
  if (e.status === 0) return e.message // already Italian, from api.js
  if (e.status === 409) return "C'è già una generazione in corso: attendi che finisca prima di riprovare."
  if (e.status === 404) return 'Non trovato: potrebbe essere stato cancellato nel frattempo.'
  if (e.status === 400) return 'Richiesta non valida. Controlla i dati inseriti.'
  return 'Si è verificato un errore imprevisto. Riprova.'
}
