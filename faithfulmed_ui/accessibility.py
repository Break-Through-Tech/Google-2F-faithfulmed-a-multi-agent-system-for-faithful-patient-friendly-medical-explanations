"""Browser speech controls. Voice availability depends on the browser and device."""

READ_ALOUD_JS = r"""async (text, language = 'English') => {
    if (!text || !String(text).trim()) { alert('There is no explanation to read yet.'); return; }
    if (!('speechSynthesis' in window)) { alert('Read aloud is unavailable in this browser.'); return; }
    const languages = {English:'en',Spanish:'es',Hindi:'hi',French:'fr',Arabic:'ar','Mandarin Chinese':'zh'};
    const code = languages[language];
    let voices = window.speechSynthesis.getVoices();
    if (!voices.length) {
        await new Promise(resolve => {
            window.speechSynthesis.addEventListener('voiceschanged', resolve, {once:true});
            setTimeout(resolve, 1000);
        });
        voices = window.speechSynthesis.getVoices();
    }
    const voice = voices.find(v => v.lang.toLowerCase().startsWith(code));
    if (!voice) { alert('No voice for this language is installed. Use the written explanation or install a browser/device voice.'); return; }
    const plain = String(text).replace(/!?\[([^\]]+)\]\([^)]+\)/g,'$1')
        .replace(/https?:\/\/\S+/g,'').replace(/[#*_`]/g,'');
    window.speechSynthesis.cancel();
    const utterance = new SpeechSynthesisUtterance(plain);
    utterance.voice = voice; utterance.lang = voice.lang; utterance.rate = 0.9;
    window.speechSynthesis.speak(utterance);
}"""

STOP_SPEECH_JS = "() => { if ('speechSynthesis' in window) window.speechSynthesis.cancel(); }"
