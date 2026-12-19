import { useEffect, useState } from 'react';

const isTouchLayout = () =>
  window.matchMedia('(pointer: coarse)').matches || window.innerWidth <= 800;

/** Phone / Tablet Touch: Swap Vega for Full-Width Visuals. Desktop Keeps the Charts. */
const useTouchLayout = () => {
  const [touch, setTouch] = useState(isTouchLayout);

  useEffect(() => {
    const mq = window.matchMedia('(pointer: coarse)');
    const update = () => setTouch(mq.matches || window.innerWidth <= 800);
    mq.addEventListener('change', update);
    window.addEventListener('resize', update);
    return () => {
      mq.removeEventListener('change', update);
      window.removeEventListener('resize', update);
    };
  }, []);

  return touch;
};

export default useTouchLayout;
