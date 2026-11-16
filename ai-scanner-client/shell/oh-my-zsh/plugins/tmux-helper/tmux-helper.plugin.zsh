# Oh My Zsh loads completions from this plugin's directory before sourcing it.
function tm() {
  emulate -L zsh
  local action=${1:-help}
  (( $# )) && shift

  case $action in
    help|-h|--help)
      print -r -- 'tm new NAME          Maak een sessie'
      print -r -- 'tm attach SESSION    Open een bestaande sessie'
      print -r -- 'tm detach            Verlaat tmux en laat de sessie draaien'
      print -r -- 'tm switch SESSION    Wissel binnen tmux van sessie'
      print -r -- 'tm list / tm ls      Toon sessies'
      print -r -- 'tm rename NAME       Hernoem de huidige sessie'
      print -r -- 'tm kill SESSION      Stop de opgegeven sessie'
      print -r -- 'tm raw ...           Geef argumenten direct aan tmux door'
      return 0
      ;;
  esac

  if (( ! $+commands[tmux] )); then
    print -u2 -- 'tm: tmux is niet geïnstalleerd'
    return 127
  fi

  case $action in
    new|attach|switch|rename|kill)
      if (( $# != 1 )) || [[ -z $1 ]]; then
        print -u2 -- "tm: $action vereist precies één naam (zie tm help)"
        return 2
      fi
      case $action in
        new) command tmux new-session -s "$1" ;;
        attach) command tmux attach-session -t "=$1" ;;
        switch) command tmux switch-client -t "=$1" ;;
        rename) command tmux rename-session -- "$1" ;;
        kill) command tmux kill-session -t "=$1" ;;
      esac
      ;;
    detach)
      if (( $# )); then
        print -u2 -- 'tm: detach accepteert geen argumenten'
        return 2
      fi
      command tmux detach-client
      ;;
    list|ls)
      if (( $# )); then
        print -u2 -- 'tm: list accepteert geen argumenten'
        return 2
      fi
      command tmux list-sessions
      ;;
    raw) command tmux "$@" ;;
    *)
      print -u2 -- "tm: onbekende actie: $action (zie tm help)"
      return 2
      ;;
  esac
}
