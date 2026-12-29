# The fleet log's lines (flog in lib.sh): techne's shared log schema, written by
# the one jq each line starts. It gets the message and the event's own fields, NAME
# then VALUE, in turn; every value is text, but a NAME ending in ":" takes a
# JSON scalar (duration_ms: 12).

# A token of a published form is masked in any text (Anthropic, GitHub, AWS, Slack): the shared
# schema's x-tokens. highs_and_lows is none.
def token_start: "sk-ant-|gh[pousr]_|github_pat_|x(?:ox[a-z]|app|wfp)[.-]|A[KS]IA";
def tokens:
  if test(token_start) then
    gsub("sk-ant-[A-Za-z0-9_-]{16,}|(?:gh[pousr]|github_pat)_(?:[A-Za-z0-9]{16,}|[A-Za-z0-9]+_eyJ)[A-Za-z0-9_.-]*|x(?:ox[a-z]|app|wfp)[.-][A-Za-z0-9_.%-]{16,}|A[KS]IA[0-9A-Z]{16}"; "[masked]")
  else . end;

# The first $n characters, less a token the cut goes through: what is left of one can be too short
# to be told by its form.
def head($n):
  .[:$n]
  | (([match("[^A-Za-z0-9_.%-]"; "g").offset] | last // -1) + 1) as $from
  | (.[$from:] | [match(token_start).offset][0]) as $at
  | if $at == null then . else .[:$from + $at] + "[masked]" end;

def cut($n): if length > $n then head($n) + "[cut, \($n) of \(length) characters]" else . end;

# "one" when a field of this name would hold a secret, "many" for a plural
# (tokens), which may also be a count, "" for any other name.
def secret:
  if test("pass|pwd|secret|token|key|cred|cookie|bearer|authorization|header|string|url|dsn|jwt|otp"; "i") | not then "" else
    [scan("[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|[0-9]+") | ascii_downcase] as $w
    | "(password|passwd|passphrase|secret|token|apikey)" as $end
    | "(api|private|access|secret|signing|encryption|auth|master|session|ssh|account|shared) key|auth header|connection string|database url|(db|smtp|mail|user|admin|root|ftp|proxy|login) pass" as $pair
    | reduce range($w | length) as $i ({one: -1, many: -1};
        $w[$i] as $word | "\(if $i > 0 then $w[$i - 1] else "" end) \($word)" as $two
        | if ($word | test("^(passcode|pwd|authorization|cookie|creds?|credentials?|bearer|jwt|otp|dsn|(access|secret|private)key)$|\($end)$")) or ($two | test("^(\($pair))$"))
          then .one = $i
          elif ($word | test("^cookies$|\($end)s$")) or ($two | test("^(\($pair))s$"))
          then .many = $i else . end)
    | if $w[([.one, .many] | max) + 1:] | any(IN("count", "counts", "len", "length", "size", "type", "types", "name", "names", "kind",
          "path", "paths", "file", "files", "dir", "env", "var", "field", "label", "limit", "budget", "usage", "total", "prefix",
          "hint", "present", "exists", "missing", "set", "ok", "expiry", "expires", "ttl", "scope", "scopes", "id", "ids", "per",
          "char", "chars", "index", "position", "offset", "status", "valid", "source", "age", "cost", "rate", "loss", "accuracy"))
      then "" elif .one >= 0 then "one" elif .many >= 0 then "many" else "" end
  end;

# The patterns of applog.py, the shared Python writer, one for one.
def space: "[\\s\\x1c-\\x1f]"; # as Python counts one
def gap: "\(space)*(?:\\\\+[nrt]\(space)*){0,8}";
def wordy: "\\p{L}\\p{N}_"; # as Python's \w: every number (\u00b2) and no combining mark
def ends: "(?=[ \\t]*(?:[,)\\]}>\\r\\n]|\\\\+[nr]|\\z)|[ \\t]+[\(wordy).-]+=[^\\s=,)\\]}>])";
def named: "(?:(?<![\(wordy).-])([\(wordy).-]+)(\\\\*[\"'])?|([\"'])([\(wordy) .-]+)\\\\*\\3)\(gap)([:=])\(gap)|[(\\[]\(gap)[bBuU]?(\\\\*[\"'])([\(wordy) .-]+)\\6\(gap)(,)\(gap)";
def unset: "None|null|[Tt]rue|[Ff]alse|(\\\\*[\"'])\\1";
def shown($kind): test("^(?:\(unset)\(if $kind == "many" then "|-?[0-9]+(?:\\.[0-9]+)?" else "" end))\(ends)");
def quoted: "^(?:[bBuUrR]{0,2}(?:(?:'(?:[^'\\\\]|\\\\[^\\\\]|\\\\{2,}(?![\\\\\"']))*(?:'|\\\\?\\z)|\"(?:[^\"\\\\]|\\\\[^\\\\]|\\\\{2,}(?![\\\\\"']))*(?:\"|\\\\?\\z))\(ends)|\\\\*[\"'][\\s\\S]*))";
def rest: "(?:(?:[(\\[{]|\\\\[nr])[\\s\\S]*)?"; # an open bracket or an escaped line end: where the value ends is not certain
def bare($mark):
  if $mark == "=" then "^(?:(?!,\(space)*[\(wordy).-]+\(space)*=|\\\\[nr])[^)\\]}(\\[{\\n])*\(rest)"
  elif $mark == ":" then "^[^\\n(\\[{]*\(rest)"
  else "^(?:(?!\\\\[nr])[^,)\\]}(\\[{\\n])*\(rest)" end;
def upto($re): (match($re) | .length) // 0;

# $t from $at on, with what follows a secret-looking name masked. In a JSON text ($valid)
# a name without quotes is part of a string: before a colon it may be prose, and
# its value ends with that string. $valid is null when jq cannot tell: then it goes to the end.
def scrubbed($t; $at; $valid):
  $t[$at:] as $r
  | (first($r | match(named)) // null) as $m
  | if $m == null then $r else
      ($m.offset + $m.length) as $end | $r[$end:] as $v
      | ($m.captures | if .[4].string != null then .[4] else .[7] end | .offset + .length) as $after
      | [$m.captures[].string] as [$bare, $quote, $_q, $quoted, $mark, $_f, $first]
      | $t[:$at + $m.offset] as $before
      | (($bare // $quoted // $first) | secret) as $kind
      | (if $kind == "" and $bare != null and ($bare | test("^[nrt]")) and ($before | endswith("\\"))
         then $bare[1:] | secret else $kind end) as $kind
      | ($bare != null and $quote == null) as $inside
      | (if $kind == "" or ($v | shown($kind))
           or ($inside and $mark == ":" and ($before | test("(?:[\"'{\\r\\n\\\\]|\\\\[nrt])[ \\t]*\\z") | not)) then 0
         else
           ($v | test(quoted)) as $q
           | ($v | if $q then upto(quoted) else upto(bare($mark // ",")) end) as $len
           # Cut short: a closing bracket may be the secret's own.
           | (if $q or $mark != "=" or $valid or ($v[$len:$len + 1] | IN(")", "]", "}") | not) then $len else $v | length end) as $len
           | if $inside then
               ($v | upto("^(?:[^\"\\\\]|\\\\[\\s\\S])*")) as $string
               | if $valid == null then $v | length
                 elif $valid | not then $len
                 elif $v[:$string] | shown($kind) then 0 else $string end
             else $len end
         end) as $len
      # After a plain name go on from its separator: the gap may hold the line end that the next
      # name is read by, or its first letter (login:\\token=).
      | if $len == 0 or ($v[:$len] | test("^\(space)*\\z")) then $r[:$after] + scrubbed($t; $at + $after; $valid)
        else $r[:$end] + "[masked]" + scrubbed($t; $at + $end + $len; $valid) end
    end;

# Whether a text starts as JSON does; a tag ([ERROR]), a template ({name}) or a path does not.
def json_like:
  test("^\ufeff?[ \\t\\r\\n]*[{\\[]")
  and test("^\ufeff?[ \\t\\r\\n]*[{\\[]\(gap)(?:[bBuU]?\\\\*[\"']|[{\\[(\\]}]|-?[0-9]|(?:null|true|false|None|True|False)\\b)");

# Whether the text is JSON as other parsers read it: they take half a surrogate pair (a cut
# emoji) and refuse a byte order mark. Null when it nests deeper than jq goes (256 levels
# before 1.8). jq also takes numbers JSON has no form for (01, .5): there a value ends with its
# string as well.
def valid:
  if startswith("\ufeff") then false else
    if test("\\\\u[dD][89a-fA-F]") then gsub("\\\\(?:\\\\|u[dD][89a-fA-F][0-9a-fA-F]{2})"; "x") else . end
    | try (fromjson | true) catch (if test("^Exceeds depth") then null else false end)
  end;

# A text field: searched for secrets only when it starts as JSON does.
def clean:
  if json_like then
    length as $n | (if $n > 4096 then head(4096) else . end) | valid as $valid
    | scrubbed(.; 0; $valid) + (if $n > 4096 then "[cut, 4096 of \($n) characters]" else "" end)
  else cut(4096) end;

# Masked before it is measured: the end of a token has no prefix to know it by.
def tail($n): tokens | if length > $n then "[cut, last \($n) of \(length) characters]" + .[-$n:] else . end;

def value($name):
  ($name | secret) as $kind
  | if $kind == "" then
      if type != "string" then . elif $name == "exception.stacktrace" and (json_like | not) then tail(16384) else clean end
    elif . == null or . == "" or type == "boolean" or ($kind == "many" and type == "number") then .
    else "[masked]" end;

# Whether a value keeps the schema's type for this name; null when it names no such field.
def fits($name):
  if $name == "outcome" then IN("success", "failure", "cancelled")
  elif $name == "duration_ms" then type == "number" and . >= 0
  elif $name == "exception.type" then type == "string" and . != ""
  elif $name == "exception.message" or $name == "exception.stacktrace" then type == "string"
  else null end;

def hex($n): type == "string" and test("^(?!0+$)[0-9a-f]{\($n)}$");
def core: IN("ts", "level", "target", "event", "message", "service", "version", "run_id", "trace_id", "span_id");
def free($line): if core or (. as $n | $line | has($n)) then "field.\(.)" | free($line) else . end;

# $v read as a JSON number, truth value or null; anything else, and a number JSON cannot hold, stays text.
def scalar($v):
  if $v | test("^(?:null|true|false|-?(?:0|[1-9][0-9]*)(?:\\.[0-9]+)?(?:[eE][+-]?[0-9]+)?)\\z") | not then $v else
    ($v | fromjson) as $n
    # Whole numbers are compared as digits: a double cannot tell the last ones apart.
    | (if $v | startswith("-") then "9223372036854775808" else "18446744073709551615" end) as $most
    | if ($n | type) != "number" then $n
      elif $v | test("[.eE]") then (if ($n | fabs) >= 1.7976931348623157e308 then $v else $n end)
      elif $v | ltrimstr("-") | [length, .] > [($most | length), $most] then $v else $n end
  end;

# The event's own fields from NAME then VALUE, in turn, each value as it may be shown. The first of a name counts.
def own($args):
  reduce range(0; $args | length; 2) as $i ({};
    ($args[$i] | endswith(":")) as $typed
    | ($args[$i] | if $typed then .[:-1] else . end) as $name
    | if has($name) then . else .[$name] = ($args[$i + 1] | if $typed then scalar(.) else . end | value($name)) end);

# The line as an object: the program's keys ($by), then the event's own fields.
def line($by; $own):
  # A line about another run, trace or span names it. The program's span is no span of another trace.
  ($own.run_id | if type == "number" and . == floor then tojson elif type == "string" and . != "" then . else null end) as $run
  | (if $own.trace_id | hex(32) then $own.trace_id else null end) as $trace
  | ($trace // $by.trace_id) as $in
  | (if $in != "" and ($own.span_id | hex(16)) then $own.span_id else null end) as $span
  | {ts: $by.ts, level: $by.level, target: $by.target,
     event: ($own.event | if . == null or . == "" then null elif type == "string" then . else tojson end),
     message: ($by.message | cut(4096)), service: $by.service, version: $by.version, run_id: ($run // $by.run_id)}
  | if $in != "" then .trace_id = $in else . end
  | if $span then .span_id = $span elif $in != "" and $trace == null then .span_id = $by.span_id else . end
  | reduce ($own | keys_unsorted[]) as $name (.;
      if $name == "event" or ($name == "run_id" and $run) or ($name == "trace_id" and $trace) or ($name == "span_id" and $span) then . else
        . as $line
        | ($name | cut(4096) | tokens | if ($own[$name] | fits($name)) == false then "field.\(.)" else . end | free($line)) as $as
        | .[$as] = $own[$name]
      end)
  # Who called, when something did.
  | reduce ("parent_span_id", "caller_session", "parent_trace") as $name (.;
      if ($by[$name] // "") == "" or has($name) then . else .[$name] = $by[$name] end);

# As text on one line: some readers split on these three, which JSON lets through.
def text:
  reduce (["\u0085", "\\u0085"], ["\u2028", "\\u2028"], ["\u2029", "\\u2029"]) as [$raw, $written] (tojson;
    if contains($raw) then split($raw) | join($written) else . end) | tokens;

def fitted:
  text as $whole | ($whole | utf8bytelength + 1) as $bytes
  | if $bytes <= 131072 then $whole else
      "the line was \($bytes) bytes, over 131072; its own fields were left out" as $said
      | with_entries(select((.key | core) or (. as $e | $e.value | fits($e.key)))) as $kept
      | ($kept | .log_error = $said | text) as $short
      | if ($short | utf8bytelength) < 131072 then $short else
          $kept
          | with_entries(.key as $k | if .value | type != "string" then . elif $k == "exception.stacktrace" then .value |= tail(1000) else .value |= cut(1000) end)
          | .log_error = "\($said), and its texts cut to 1000 characters" | text
        end
    end;

# The same for a terminal: the event's own fields as name=value, no control character raw.
def plain($by; $own):
  # The message is cut before its tokens are looked for: jq counts from the text's start for each.
  [$by.level, ($by.message | cut(4096)), ($own | to_entries[] | "\(.key)=\(.value)")] | join(" ") | tokens
  | if test("[\\x00-\\x1f\u007f-\u009f\u2028\u2029]") then text[1:-1] | gsub("[\u007f-\u009f]"; "?") else . end;

# The message, then the event's own fields: as arguments, or in a file with two dots and a NUL after
# each. A half character at a value's end can take what follows it (jq 1.7): a dot or both, not the NUL.
($ARGS.named.long | if . then split("\u0000")[:-1] | map(if endswith("..") then .[:-2] else rtrimstr(".") end) else $ARGS.positional end) as $args
| ($ARGS.named | .message = $args[0]) as $by | own($args[1:]) as $own | line($by; $own) | fitted, plain($by; $own)
