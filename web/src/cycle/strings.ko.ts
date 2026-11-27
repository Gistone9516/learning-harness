// 키트 공통 화면 문구(WB-1). 과목에 따라 달라지는 문구는 없다. 화면 코드는 문구를 여기서만 가져온다.

export const S = {
  appTitle: "학습 사이클",

  // 토큰 입력과 과목 선택
  gateTitle: "접속 토큰",
  gateHint: "서버 토큰을 한 번 입력하면 이 기기에 저장됨",
  gateSubmit: "들어가기",
  gateBad: "토큰이 맞지 않음. 다시 입력",
  subjectsTitle: "과목 선택",
  subjectsEmpty: "열 수 있는 과목이 없음",
  loading: "불러오는 중",
  modePractice: "연습",
  modeSandbox: "샌드박스",
  routeUnknown: "없는 주소임. 과목을 골라 주세요",

  // 시트 맨 위 한 줄
  preparing: "준비 중",
  predictPrompt: "실행하기 전에 어떤 결과가 나올지 적어 보기",
  comparePrompt: "이제 실행해서 비교",
  trackDone: "트랙 완료",

  // 입력 칸 제목
  titlePredict: "내 예측",
  titleCompare: "비교",
  titleExplain: "내 설명",
  titleReexplain: "다시 설명",
  titleAnswer: "내 답",
  titleDispute: "이의",
  titleTopic: "오늘 수업",
  titleSandbox: "내 설명",

  // 주 버튼
  btnSend: "보내기",
  btnNext: "다음",
  btnRetryIdle: "다시 시도",
  btnResend: "다시 보내기",
  btnFinalDone: "다 고쳤음",
  btnDispute: "이의 보내기",
  btnCancel: "취소",
  btnReview: "방금 것 봐 줘",

  // 판정 표시(WB-9)
  verdictLabel: {
    correct: "맞음",
    partial: "부분",
    wrong: "틀림",
    hold: "보류",
  },
  holdNote: "근거가 부족해 판정을 보류함",
  labelGood: "좋았던 점",
  labelLook: "더 볼 곳",

  // 도착 카드(WB-26)
  arrivalLabel: "도착",
  arrivalMore: "자세히",
  arrivalLess: "접기",

  // 용어 뜻(WB-23, WB-24)
  termLookup: "뜻 보기",
  termFailed: "뜻을 가져오지 못함",

  // 워밍업 비교(WB-11)
  comparePrediction: "내 예측",
  compareResult: "실행 결과",
  compareNoRun: "실행 기록 없음",

  // 실행 기록(WB-12)
  runsCount: (n: number) => `실행 기록 ${n}개`,
  runMore: "더 보기",
  runLess: "접기",
  needRun: "먼저 터미널에서 실행",

  // 더보기 메뉴(WB-8)
  menuLabel: "더보기",
  menuHint: "힌트",
  menuReveal: "정답 보기",
  menuDispute: "이의 제기",
  menuResetVm: "VM 되돌리기",
  menuTopic: "오늘 수업",
  menuToSandbox: "샌드박스로",
  menuToPractice: "연습으로",
  resetConfirm: "실습 VM을 처음 상태로 되돌릴까?",
  resetConfirmYes: "되돌리기",

  // 정답 공개 확인(WB-10)
  revealConfirm: "정답을 보면 이 단위는 실패로 기록됨. 볼까?",
  revealYes: "보기",

  // 대기와 오류(WB-13, WB-14, WB-16)
  busy: "처리 중",
  networkError: "서버에 닿지 못함. 다시 보내기를 눌러 주세요",
  errPhase: "지금은 할 수 없는 행동",
  errBadInput: "입력이 너무 길거나 형식이 맞지 않음",
  errVm: "실습 VM을 쓸 수 없음",
  errInternal: "서버 오류",

  // 과제 한 줄과 진행 점
  taskInsert: "터미널에 넣기",
  taskExpand: "펼치기",
  taskCollapse: "접기",
  sheetHandle: "시트 높이 조절",
  fullscreenOn: "전체 화면",
  fullscreenOff: "전체 화면 끄기",
  fullscreenFail: "이 브라우저에서는 전체 화면을 열 수 없어요",
  areaDone: "완료",
  sandboxTask: "샌드박스",
  // 중요도 별(WB-30)
  starsLabel: { 3: "매일 쓴다", 2: "상황이 오면 쓴다", 1: "알아 두면 좋다" } as Record<1 | 2 | 3, string>,
  // 도착지 고정 칸(WB-31)
  arrivalUsage: "현업 쓰임",
  arrivalFiles: "관련 파일",
  // 디렉터리 지도(WB-32)
  mapOpen: "디렉터리 지도",
  mapClose: "닫기",
  mapTitle: "디렉터리 지도",
  topicHolder: "오늘 수업 주제 (60자까지)",

  // 사용한 명령 기록(WB-39 ~ WB-41)
  paneLearn: "학습",
  paneHistory: "기록",
  paneSwitchLabel: "칸 전환",
  historyEmpty: "아직 오류 없이 끝난 명령이 없어요",
  relNow: "방금",
  relMin: (n: number) => `${n}분 전`,
  relHour: (n: number) => `${n}시간 전`,
  relDay: (n: number) => `${n}일 전`,

  // VM 띠(WB-20)
  vmConnecting: "연결 중",
  vmReconnecting: "다시 연결 중",
  vmResetFailed: (detail: string) => (detail ? `되돌리기 실패: ${detail}` : "되돌리기 실패"),
  vmAbsent: "실습 VM 없음",
  vmRetry: "다시 시도",

  // 연결
  socketDown: "서버와 연결이 끊김. 다시 연결 중",
} as const;
