import type { MenuItem } from '../domain/menu'
// Original vector illustrations; no remote image dependencies.
export function FoodArt({ kind }: { kind: MenuItem['art'] }) {
  const drink = kind === 'lemonade' || kind === 'coffee'
  return (
    <svg
      className="food-art"
      viewBox="0 0 240 160"
      fill="none"
      aria-hidden="true"
    >
      <ellipse
        cx="124"
        cy="132"
        rx={drink ? 39 : 75}
        ry="10"
        fill="#293E2D"
        opacity=".09"
      />
      {drink ? (
        <>
          <path
            d="M88 30h66l-9 98q-23 13-46 0z"
            fill={kind === 'coffee' ? '#BD8F68' : '#C3D68B'}
            stroke="#fffdf5"
            strokeWidth="4"
          />
          <path
            d="M91 48h60l-4 46H95z"
            fill={kind === 'coffee' ? '#DFBE99' : '#E0EAAF'}
          />
          <path
            d="M131 98l11-85 22-7"
            stroke="#526E5A"
            strokeWidth="5"
            strokeLinecap="round"
          />
          <path
            d="M101 61l17-4 4 17-17 3z M127 78l16 3-3 16-16-3z"
            fill="#fff"
            opacity=".44"
          />
          <ellipse
            cx="121"
            cy="31"
            rx="32"
            ry="7"
            fill={kind === 'coffee' ? '#72503B' : '#B7CB78'}
            stroke="#fffdf5"
            strokeWidth="3"
          />
          {kind === 'lemonade' && (
            <>
              <circle
                cx="91"
                cy="43"
                r="20"
                fill="#F4DC79"
                stroke="#FFF5C5"
                strokeWidth="4"
              />
              <path
                d="M91 26v34 M74 43h34 M79 31l24 24 M103 31L79 55"
                stroke="#FFF4BB"
                strokeWidth="2"
              />
              <path
                d="M118 39q-26-29-27-9 7 17 27 9 M118 39q26-30 27-10-6 17-27 10"
                fill="#668D51"
              />
            </>
          )}
        </>
      ) : (
        <>
          <ellipse
            cx="120"
            cy="85"
            rx="83"
            ry="55"
            fill="#FDFCF5"
            stroke="#fff"
            strokeWidth="3"
          />
          <ellipse
            cx="120"
            cy="85"
            rx="68"
            ry="43"
            fill="#F5F1E5"
            stroke="#E6E0D2"
          />
          {kind === 'hummus' && (
            <>
              <ellipse cx="120" cy="85" rx="54" ry="32" fill="#E8CE99" />
              <path
                d="M87 85c0-27 73-25 69 3-3 20-49 17-49 1 0-12 30-12 29 1"
                stroke="#C5A66E"
                strokeWidth="5"
                strokeLinecap="round"
              />
              <ellipse cx="124" cy="85" rx="13" ry="8" fill="#ADAA4E" />
              <path
                d="M169 55l36 33-37 7z"
                fill="#D4AF72"
                stroke="#B58C52"
                strokeWidth="2"
              />
              <circle cx="89" cy="76" r="3" fill="#A65232" />
              <circle cx="98" cy="104" r="2" fill="#A65232" />
            </>
          )}
          {kind === 'salad' && (
            <>
              {[
                [84, 64],
                [111, 67],
                [143, 65],
                [161, 87],
                [134, 99],
                [101, 104],
                [78, 91],
                [117, 86],
              ].map(([x, y], i) => (
                <ellipse
                  key={i}
                  cx={x}
                  cy={y}
                  rx="19"
                  ry="12"
                  transform={'rotate(' + i * 31 + ' ' + x + ' ' + y + ')'}
                  fill={i % 2 ? '#7E9D62' : '#A4B47A'}
                />
              ))}
              <path
                d="M89 62l21 14-22 12z M139 83l23 10-18 18z M119 52l25 3-13 18z"
                fill="#C8A374"
              />
              <circle cx="93" cy="94" r="9" fill="#C6694D" />
              <circle cx="150" cy="70" r="9" fill="#C6694D" />
              <path
                d="M106 82q12-12 24 0 M116 105q12-12 24 0"
                stroke="#E6B3C0"
                strokeWidth="4"
              />
            </>
          )}
          {kind === 'halloumi' && (
            <>
              {[0, 1, 2].map((i) => (
                <g
                  key={i}
                  transform={'translate(' + i * 26 + ' ' + i * 4 + ')'}
                >
                  <path
                    d="M78 58l26 8-10 42-27-9z"
                    fill="#E7C782"
                    stroke="#C5A265"
                  />
                  <path
                    d="M78 70l21 6 M75 81l21 6 M72 92l21 6"
                    stroke="#9A733F"
                    strokeWidth="3"
                  />
                </g>
              ))}
              <path
                d="M162 60a17 17 0 1 0 9 26z"
                fill="#E6CA68"
                stroke="#FBEEB3"
                strokeWidth="3"
              />
            </>
          )}
          {kind === 'chicken' && (
            <>
              <path
                d="M80 91c-20-40 31-52 54-22s-30 58-54 22"
                fill="#BC8050"
                stroke="#9A633B"
                strokeWidth="2"
              />
              <path
                d="M86 65l28 35 M98 59l29 35 M80 79l18 25"
                stroke="#805538"
                strokeWidth="4"
                strokeLinecap="round"
              />
              <path
                d="M138 60q28-20 30 5-25 20-30-5 M143 83q30-22 32 3-25 22-32-3 M126 108q17-27 33-7-10 20-33 7"
                fill="#79985D"
              />
            </>
          )}
          {kind === 'fries' && (
            <>
              {[0, 1, 2, 3, 4, 5, 6, 7, 8, 9].map((i) => (
                <rect
                  key={i}
                  x={79 + (i % 5) * 15}
                  y={58 + Math.floor(i / 5) * 18}
                  width="9"
                  height="48"
                  rx="3"
                  transform={
                    'rotate(' +
                    ((i % 3) - 1) * 22 +
                    ' ' +
                    (79 + (i % 5) * 15) +
                    ' 85)'
                  }
                  fill={i % 2 ? '#D6AA57' : '#E7C274'}
                  stroke="#C99D50"
                />
              ))}
              <circle cx="156" cy="95" r="16" fill="#EDE6D9" />
              <circle cx="156" cy="95" r="12" fill="#A85B41" />
            </>
          )}
          {kind === 'cake' && (
            <>
              <path d="M81 73l61-25 19 60-52 14-28-12z" fill="#BDC29A" />
              <path d="M81 73l28 13 52-22-19-16z" fill="#DBDFBA" />
              <path d="M82 90l28 13 49-20" stroke="#FCF1D8" strokeWidth="9" />
              <path
                d="M105 72l34-14 M117 77l28-11"
                stroke="#7E8B57"
                strokeWidth="4"
                strokeDasharray="3 5"
              />
            </>
          )}
          {kind !== 'salad' && (
            <>
              <path
                d="M74 108q-16-24-21-7 8 13 21 7 M74 108q5-26 16-12-2 16-16 12"
                fill="#728D58"
              />
              <path d="M69 112l14-15" stroke="#4E7043" strokeWidth="2" />
            </>
          )}
        </>
      )}
    </svg>
  )
}
