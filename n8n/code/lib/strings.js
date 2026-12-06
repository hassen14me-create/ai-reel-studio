// What the code itself says to a shop (the agent writes everything else). Keys are the shop's language: ar-iq Iraqi, ar other Arabic, en English.
const STRINGS = {
  'ar-iq': {
    card: 'هذي الصور. أسوي الفيديو؟', make_it: 'سويه', change: 'أغير شي', approve: 'تمام، عجبني',
    making: 'تمام، دا أسوي الفيديو هسه. من يخلص أدزه إلك هنا.', busy: 'الفيديو دا ينسوى هسه، من يخلص أدزه إلك هنا.',
    video_ready: 'خلص الفيديو. شوفه وكلي شرايك.', delivered: 'عاشت إيدك، وصل الفيديو. أي وقت تريد غيره دز الصور.',
    error: 'صار عندنا خلل بسيط ودا نصلحه هسه. راح أرجعلك من يخلص.',
    blocked: 'هذا البوت مو متاح لحسابك هسه. تواصل ويانا حتى نفعّله إلك.',
  },
  ar: {
    card: 'هذه الصور. هل أبدأ بتجهيز الفيديو؟', make_it: 'ابدأ', change: 'تغيير شيء', approve: 'موافق',
    making: 'تمام، جارٍ تجهيز الفيديو الآن. سأرسله إليك هنا فور انتهائه.', busy: 'الفيديو قيد التجهيز الآن، وسأرسله إليك هنا فور انتهائه.',
    video_ready: 'الفيديو جاهز. شاهده وأخبرني برأيك.', delivered: 'تم، شكرًا لك. أرسل الصور متى أردت فيديو جديدًا.',
    error: 'حدث خلل بسيط ونعمل على إصلاحه الآن. سأعود إليك فور انتهائه.',
    blocked: 'هذا البوت غير متاح لحسابك حاليًا. تواصل معنا ليتم تفعيله لك.',
  },
  en: {
    card: 'Here are the images. Shall I make the video?', make_it: 'Make it', change: 'Change something', approve: 'Approve',
    making: 'Great, I am making the video now. I will send it here when it is ready.', busy: 'The video is being made now. I will send it here when it is ready.',
    video_ready: 'Your video is ready. Have a look and tell me what you think.', delivered: 'Done, thank you. Send photos any time you want a new one.',
    error: 'We hit a small problem and are fixing it now. I will get back to you soon.',
    blocked: 'This bot is not available for your account yet. Please get in touch with us to have it switched on.',
  },
};
const say = (language, key) => (STRINGS[language] || STRINGS['ar-iq'])[key];
