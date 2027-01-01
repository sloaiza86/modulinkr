import { useEffect, useImperativeHandle, useRef, useState } from 'react';
import { flushSync } from 'react-dom';
import { DropletIcon, ThermometerIcon, Volume2Icon, WavesIcon, WindIcon } from 'lucide-react';
import timeline from "@/assets/welcome/sevilla-v4-timeline.json";
import { Button } from "@/components/ui/button.tsx";
import { formatMeasurement, localizedPercentText } from "@/lib/measurement";
import { setupCopy } from "@/setup/setup-copy";
import { playWelcome, reduceMotion, selectedClip } from "@/setup/welcome-playback.ts";
import "../../../setup/welcome-film.css";
const icons = { temperature: ThermometerIcon, noise: Volume2Icon, river: WavesIcon, wind: WindIcon, humidity: DropletIcon };
function WelcomeOverlay({ locale }) {
    const format = new Intl.NumberFormat(Intl.NumberFormat.supportedLocalesOf(locale).length ? locale : 'ca');
    const readings = setupCopy[locale].welcome.readings;
    return <>
    <svg className="welcome-markers">
      <g className="welcome-echo" fill="none" strokeLinejoin="round" strokeLinecap="round"/>
      <path className="welcome-stem" fill="none" stroke="#FBBD01" strokeLinecap="round" strokeWidth={1.25}/>
    </svg>
    <div className="welcome-reading" hidden>
      {timeline.measurements.map(({ id, value, unit }) => {
            const key = id;
            const Icon = icons[key];
            const number = format.format(value);
            const measured = unit === '%' ? localizedPercentText(number + unit, locale) : formatMeasurement(number, unit);
            return <span data-reading={id} key={id} hidden>
          <Icon strokeWidth={1.85}/>{readings[key]}<i /><strong>{measured}</strong>
        </span>;
        })}
    </div>
    <div className="welcome-symbol"/>
  </>;
}
export function WelcomeFilm({ ref, locale, children }) {
    const stage = useRef(null);
    const film = useRef(null);
    const current = useRef(null);
    const [visible, setVisible] = useState(false);
    const copy = setupCopy[locale];
    useEffect(() => {
        const video = film.current;
        if (video && !reduceMotion().matches && !video.src)
            video.src = selectedClip();
        return () => { current.current?.stop(); current.current = null; };
    }, []);
    useImperativeHandle(ref, () => ({
        start(installer) {
            if (current.current)
                return current.current;
            const origin = installer.querySelector('header img');
            if (!stage.current || !origin || reduceMotion().matches)
                return;
            flushSync(() => setVisible(true));
            const playing = playWelcome(stage.current, installer, origin);
            current.current = playing;
            void playing.finished.then(() => {
                if (current.current !== playing)
                    return;
                current.current = null;
                setVisible(false);
            });
            return playing;
        },
    }));
    return <div ref={stage} className="setup-welcome" hidden={!visible}>
    <div aria-hidden="true">
      {visible && <div inert className="welcome-login">{children}</div>}
      <div className="welcome-paper"/>
      <div className="welcome-projection">
        <canvas width={72} height={72}/>
        <video ref={film} playsInline preload="auto" disablePictureInPicture/>
      </div>
      {visible && <WelcomeOverlay locale={locale}/>}
    </div>
    <Button type="button" className="welcome-skip" variant="outline">{copy.welcome.skip}</Button>
  </div>;
}
