import { useEffect, useRef, useState } from 'react'
import { useApp } from './hooks.js'
import Icon from './Icon.jsx'

// A finger that moved at least this many pixels sideways turns the photo.
const SWIPE = 40

// A small photo of a listing: a click opens it in PhotoViewer.
export function PhotoButton({ photo, number, count, onOpen }) {
  const { t } = useApp()
  return (
    <button
      type="button"
      className="photo"
      aria-haspopup="dialog"
      aria-label={`${t.fields.image} ${t.photos.number(number, count)}`}
      onClick={(event) => {
        // Safari does not focus a clicked button; a closed dialog gives the focus back to where it was
        event.currentTarget.focus()
        onOpen()
      }}
    >
      <img src={photo.url} alt="" />
    </button>
  )
}

// The photos of a listing one by one on the whole screen, from photos[index] on. The browser closes the dialog on Esc.
export default function PhotoViewer({ photos, index, onClose }) {
  const { t } = useApp()
  const dialog = useRef(null)
  const touchX = useRef(null)
  const [current, setCurrent] = useState(index)

  useEffect(() => dialog.current.showModal(), [])

  // after the last photo comes the first one
  const turn = (step) => setCurrent((number) => (number + step + photos.length) % photos.length)

  // Two fingers zoom the photo, and one finger moves a zoomed photo: neither turns it.
  function startTouch({ touches }) {
    touchX.current = touches.length === 1 && window.visualViewport.scale < 1.01 ? touches[0].clientX : null
  }

  function endTouch({ changedTouches }) {
    if (touchX.current === null) return
    const shift = changedTouches[0].clientX - touchX.current
    if (Math.abs(shift) >= SWIPE) turn(shift < 0 ? 1 : -1)
  }

  return (
    <dialog
      ref={dialog}
      className="viewer"
      aria-label={t.fields.image}
      onClose={onClose}
      onClick={(event) => event.target === event.currentTarget && event.currentTarget.close()}
      // the focus stays on a button after a click on the photo: the keys go to the dialog
      onMouseDown={(event) => event.preventDefault()}
      onKeyDown={({ key }) => {
        if (key === 'ArrowLeft') turn(-1)
        if (key === 'ArrowRight') turn(1)
      }}
      onTouchStart={startTouch}
      onTouchEnd={endTouch}
    >
      <img key={photos[current].id} src={photos[current].url} alt="" />
      <div className="viewer-bar">
        <button type="button" aria-label={t.photos.previous} onClick={() => turn(-1)}>
          <Icon name="back" size={24} />
        </button>
        <span aria-live="polite">{t.photos.number(current + 1, photos.length)}</span>
        <button type="button" aria-label={t.photos.next} onClick={() => turn(1)}>
          <Icon name="next" size={24} />
        </button>
      </div>
      <button type="button" className="viewer-close" aria-label={t.close} onClick={() => dialog.current.close()}>
        <Icon name="close" size={24} />
      </button>
    </dialog>
  )
}
